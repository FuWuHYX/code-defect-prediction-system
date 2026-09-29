package com.codedefect.server.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.toolkit.Db;
import com.codedefect.server.client.EngineCommitClient;
import com.codedefect.server.client.EngineCommitClient.EngineCommit;
import com.codedefect.server.client.EngineCommitClient.EngineCommitParseResult;
import com.codedefect.server.dto.CommitParseDTO;
import com.codedefect.server.entity.AnalysisTask;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.AnalysisTaskMapper;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.CommitImportService;
import com.codedefect.server.vo.CommitParseVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.function.BiConsumer;
import java.util.stream.Collectors;

/**
 * Commit 历史解析与入库 Service 实现。
 *
 * 编排：校验项目已同步 → analysis_task(RUNNING) → 调 Engine 读取历史 →
 * 依据唯一约束 (project_id, commit_hash) 去重后批量入库 → 任务 SUCCESS；
 * 任何失败落任务 FAILED 并抛业务异常。
 *
 * 幂等性：解析前先批量查询已存在的 commit_hash 进行跳过；
 * 插入时若撞上唯一索引（如并发解析）也按跳过处理，绝不产生重复数据或报错中断。
 *
 * 任务计数口径（本阶段）：
 * - total_commits / processed_commits：Engine 本次返回的 Commit 数
 * - success_commits：本次【新入库】数量（已存在而跳过不计）
 *
 * 自动扫描复用：{@link #importRecent(Long, BiConsumer)} 与 {@link #parse(Long)}
 * 走同一套 Engine 调用 + 去重 + 分批插入逻辑，仅任务维护方式不同。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class CommitImportServiceImpl implements CommitImportService {

    /** 默认读取最近 500 条 Commit */
    private static final int DEFAULT_LIMIT = 500;

    private static final String TASK_TYPE = "FULL_ANALYSIS";
    private static final String TASK_RUNNING = "RUNNING";
    private static final String TASK_SUCCESS = "SUCCESS";
    private static final String TASK_FAILED = "FAILED";
    private static final String STAGE = "COMMIT_PARSE";

    private static final int ERROR_MAX_LENGTH = 1000;

    /** 已存在 hash 查询的 IN 批次大小 */
    private static final int HASH_QUERY_BATCH = 500;

    /** 批量插入的批次大小 */
    private static final int INSERT_BATCH_SIZE = 500;

    private final ProjectMapper projectMapper;
    private final AnalysisTaskMapper analysisTaskMapper;
    private final CommitInfoMapper commitInfoMapper;
    private final EngineCommitClient engineCommitClient;

    @Override
    public CommitParseVO parse(Long projectId) {
        // 先校验项目存在且已同步（与历史行为一致，避免对不存在项目落孤儿 RUNNING 任务）
        Project validated = getExistingProject(projectId);
        if (!StringUtils.hasText(validated.getLocalPath())) {
            throw new BusinessException(400, "项目尚未同步仓库，请先执行「同步仓库」后再解析 Commit");
        }

        // 校验通过后落 RUNNING 任务，保证解析期间任务状态对用户可见
        AnalysisTask task = createRunningTask(projectId);
        try {
            CommitImportSummary summary = importRecent(projectId, null);
            finishTask(task.getId(), TASK_SUCCESS, 100, summary.fetched(), summary.fetched(),
                    summary.inserted(), null);

            log.info("项目 Commit 解析完成 projectId={} total={} inserted={} skipped={}",
                    projectId, summary.fetched(), summary.inserted(), summary.skipped());

            return CommitParseVO.builder()
                    .projectId(projectId)
                    .taskId(task.getId())
                    .total(summary.fetched())
                    .inserted(summary.inserted())
                    .skipped(summary.skipped())
                    .build();
        } catch (Exception e) {
            String reason = truncate(e.getMessage());
            log.warn("项目 Commit 解析失败 projectId={} reason={}", projectId, reason);
            finishTask(task.getId(), TASK_FAILED, 0, 0, 0, 0, reason);
            throw new BusinessException("Commit 解析失败：" + reason);
        }
    }

    @Override
    public CommitImportSummary importRecent(Long projectId, BiConsumer<Integer, String> progressSink) {
        Project project = getExistingProject(projectId);
        if (!StringUtils.hasText(project.getLocalPath())) {
            throw new BusinessException(400, "项目尚未同步仓库，请先执行「同步仓库」后再解析 Commit");
        }
        report(progressSink, 5, "正在读取 Commit 历史");

        CommitParseDTO engineRequest = new CommitParseDTO(
                projectId,
                project.getLocalPath(),
                StringUtils.hasText(project.getDefaultBranch()) ? project.getDefaultBranch() : "main",
                DEFAULT_LIMIT
        );
        EngineCommitParseResult result = engineCommitClient.parse(engineRequest);
        List<EngineCommit> commits = result.safeCommits();
        report(progressSink, 60, "Commit 历史读取完成，开始去重入库");

        Set<String> existingHashes = findExistingHashes(projectId, commits);

        // 预过滤已存在的 hash 后组装实体，批量插入
        List<CommitInfo> pending = new ArrayList<>();
        int preSkipped = 0;
        for (EngineCommit commit : commits) {
            if (existingHashes.contains(commit.commitHash())) {
                preSkipped++;
                continue;
            }
            pending.add(toEntity(projectId, commit));
        }

        int inserted = insertCommits(pending);
        int skipped = preSkipped + (pending.size() - inserted);
        int total = result.total() != null ? result.total() : commits.size();
        report(progressSink, 100, "新增 " + inserted + " 条，跳过 " + skipped + " 条");

        return new CommitImportSummary(total, inserted, skipped);
    }

    private void report(BiConsumer<Integer, String> sink, int percent, String message) {
        if (sink == null) {
            return;
        }
        try {
            sink.accept(percent, message);
        } catch (Exception ignored) {
            // 进度回调失败不影响主导入流程
        }
    }

    /**
     * 批量查询项目下已存在的 commit_hash（按唯一约束列去重）。
     */
    private Set<String> findExistingHashes(Long projectId, List<EngineCommit> commits) {
        Set<String> hashes = commits.stream()
                .map(EngineCommit::commitHash)
                .filter(StringUtils::hasText)
                .collect(Collectors.toSet());
        if (hashes.isEmpty()) {
            return Set.of();
        }

        Set<String> existing = new HashSet<>();
        List<String> hashList = List.copyOf(hashes);
        for (int i = 0; i < hashList.size(); i += HASH_QUERY_BATCH) {
            List<String> chunk = hashList.subList(i, Math.min(i + HASH_QUERY_BATCH, hashList.size()));
            List<CommitInfo> rows = commitInfoMapper.selectList(new LambdaQueryWrapper<CommitInfo>()
                    .select(CommitInfo::getCommitHash)
                    .eq(CommitInfo::getProjectId, projectId)
                    .in(CommitInfo::getCommitHash, chunk));
            rows.forEach(row -> existing.add(row.getCommitHash()));
        }
        return existing;
    }

    /**
     * 批量入库：按 INSERT_BATCH_SIZE 分批 saveBatch（减少 500 次单行 INSERT 的往返）；
     * 若批内出现预查询后新落入的并发重复（唯一键冲突导致整批失败），
     * 回退为逐行插入以保证“重复即跳过”的幂等语义。
     *
     * @return 实际新插入的行数
     */
    private int insertCommits(List<CommitInfo> rows) {
        int inserted = 0;
        for (int i = 0; i < rows.size(); i += INSERT_BATCH_SIZE) {
            List<CommitInfo> chunk = rows.subList(i, Math.min(i + INSERT_BATCH_SIZE, rows.size()));
            try {
                Db.saveBatch(chunk, INSERT_BATCH_SIZE);
                inserted += chunk.size();
            } catch (Exception e) {
                // 批内并发重复或批量执行异常：回退逐行插入，重复按已存在跳过，
                // 非重复异常（如字段超长）由逐行路径以原始异常抛出
                log.warn("批量插入失败，回退逐行插入 batchSize={} reason={}", chunk.size(), e.getMessage());
                for (CommitInfo row : chunk) {
                    try {
                        commitInfoMapper.insert(row);
                        inserted++;
                    } catch (DuplicateKeyException dup) {
                        // 唯一索引兜底（并发解析等）：按已存在跳过
                    }
                }
            }
        }
        return inserted;
    }

    private CommitInfo toEntity(Long projectId, EngineCommit commit) {
        CommitInfo entity = new CommitInfo();
        entity.setProjectId(projectId);
        entity.setCommitHash(commit.commitHash());
        entity.setShortHash(StringUtils.hasText(commit.shortHash())
                ? commit.shortHash()
                : (commit.commitHash() != null && commit.commitHash().length() >= 7
                ? commit.commitHash().substring(0, 7) : commit.commitHash()));
        entity.setParentHash(commit.parentHash());
        entity.setAuthorName(commit.authorName());
        entity.setAuthorEmail(commit.authorEmail());
        entity.setCommitterName(commit.committerName());
        entity.setCommitMessage(commit.commitMessage());
        entity.setCommitTime(commit.commitTime());
        // 本阶段不做 Diff 分析：行数 / 文件数 / 风险等级均为默认零值或空
        entity.setAddedLines(0);
        entity.setDeletedLines(0);
        entity.setChangedFiles(0);
        entity.setAnalyzed(0);
        return entity;
    }

    private AnalysisTask createRunningTask(Long projectId) {
        LocalDateTime now = LocalDateTime.now();
        AnalysisTask task = new AnalysisTask();
        task.setProjectId(projectId);
        task.setTaskNo("COMMIT-" + projectId + "-" + System.currentTimeMillis());
        task.setTaskType(TASK_TYPE);
        task.setTaskStatus(TASK_RUNNING);
        task.setProgress(0);
        task.setCurrentStage(STAGE);
        task.setStartTime(now);
        analysisTaskMapper.insert(task);
        return task;
    }

    private void finishTask(Long taskId, String status, int progress,
                            int total, int processed, int success, String errorMessage) {
        AnalysisTask task = new AnalysisTask();
        task.setId(taskId);
        task.setTaskStatus(status);
        task.setProgress(progress);
        task.setTotalCommits(total);
        task.setProcessedCommits(processed);
        task.setSuccessCommits(success);
        task.setErrorMessage(errorMessage);
        task.setEndTime(LocalDateTime.now());
        analysisTaskMapper.updateById(task);
    }

    private Project getExistingProject(Long id) {
        if (id == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        Project project = projectMapper.selectById(id);
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        return project;
    }

    private String truncate(String text) {
        if (text == null) {
            return "未知错误";
        }
        return text.length() <= ERROR_MAX_LENGTH ? text : text.substring(0, ERROR_MAX_LENGTH);
    }
}
