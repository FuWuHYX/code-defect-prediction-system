package com.codedefect.server.service.impl;

import com.codedefect.server.client.EngineRepositoryClient;
import com.codedefect.server.client.EngineRepositoryClient.EngineSyncResult;
import com.codedefect.server.dto.RepositorySyncDTO;
import com.codedefect.server.entity.AnalysisTask;
import com.codedefect.server.entity.Project;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.AnalysisTaskMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.RepositorySyncService;
import com.codedefect.server.vo.RepositorySyncVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.regex.Pattern;

/**
 * Git 仓库同步 Service 实现。
 *
 * 编排：project.SYNCING + 任务 RUNNING → 调 Engine Clone/Pull →
 * 成功更新 project 本地信息与任务 SUCCESS，失败双方落 FAILED。
 *
 * 注意：本方法不加整体事务——调用 Engine 是长耗时远程操作，
 * SYNCING / RUNNING 状态需要在远程调用期间就对用户可见。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class RepositorySyncServiceImpl implements RepositorySyncService {

    /** projectKey 安全白名单：字母 / 数字 / - / _ */
    private static final Pattern SAFE_KEY_PATTERN = Pattern.compile("^[A-Za-z0-9_-]+$");

    private static final String SYNC_TYPE = "SYNC";
    private static final String TASK_RUNNING = "RUNNING";
    private static final String TASK_SUCCESS = "SUCCESS";
    private static final String TASK_FAILED = "FAILED";

    private static final String SYNCING = "SYNCING";
    private static final String SYNC_SUCCESS = "SUCCESS";
    private static final String SYNC_FAILED = "FAILED";

    /** error_message 落库最大长度 */
    private static final int ERROR_MAX_LENGTH = 1000;

    private final ProjectMapper projectMapper;
    private final AnalysisTaskMapper analysisTaskMapper;
    private final EngineRepositoryClient engineRepositoryClient;

    @Override
    public RepositorySyncVO sync(Long projectId) {
        Project project = getExistingProject(projectId);

        String projectKey = project.getProjectKey();
        if (projectKey == null || !SAFE_KEY_PATTERN.matcher(projectKey).matches()) {
            throw new BusinessException(400, "项目标识非法，无法作为本地仓库目录名：" + projectKey);
        }
        String localPath = "./repositories/" + projectKey;

        // 1. 任务先落 RUNNING，项目置为 SYNCING（独立提交，保证同步过程中状态可见）
        AnalysisTask task = createRunningTask(project.getId());
        markProjectSyncing(project.getId());

        // 2. 调用 FastAPI Engine 执行 Clone / Pull
        try {
            RepositorySyncDTO engineRequest = new RepositorySyncDTO(
                    project.getId(),
                    project.getRepositoryUrl(),
                    project.getDefaultBranch(),
                    localPath
            );
            EngineSyncResult result = engineRepositoryClient.sync(engineRequest);

            // 3. 成功：更新 project（status 保持 CREATED，不在本阶段改动）
            LocalDateTime now = LocalDateTime.now();
            Project update = new Project();
            update.setId(project.getId());
            update.setLocalPath(result.localPath());
            update.setLastSyncHash(result.headHash());
            update.setLastSyncTime(now);
            update.setSyncStatus(SYNC_SUCCESS);
            projectMapper.updateById(update);

            // 4. 任务完成
            finishTask(task.getId(), TASK_SUCCESS, 100, null);

            log.info("项目仓库同步成功 projectId={} operation={} head={}",
                    projectId, result.operation(), result.headHash());

            return RepositorySyncVO.builder()
                    .projectId(project.getId())
                    .taskId(task.getId())
                    .status(TASK_SUCCESS)
                    .syncStatus(SYNC_SUCCESS)
                    .operation(result.operation())
                    .localPath(result.localPath())
                    .branch(result.branch())
                    .headHash(result.headHash())
                    .build();
        } catch (Exception e) {
            // 5. 失败：project 与 task 均落 FAILED
            String reason = truncate(e.getMessage());
            log.warn("项目仓库同步失败 projectId={} reason={}", projectId, reason);

            Project failed = new Project();
            failed.setId(project.getId());
            failed.setSyncStatus(SYNC_FAILED);
            projectMapper.updateById(failed);

            finishTask(task.getId(), TASK_FAILED, 0, reason);

            throw new BusinessException("仓库同步失败：" + reason);
        }
    }

    private AnalysisTask createRunningTask(Long projectId) {
        LocalDateTime now = LocalDateTime.now();
        AnalysisTask task = new AnalysisTask();
        task.setProjectId(projectId);
        task.setTaskNo("SYNC-" + projectId + "-" + System.currentTimeMillis());
        task.setTaskType(SYNC_TYPE);
        task.setTaskStatus(TASK_RUNNING);
        task.setProgress(0);
        task.setCurrentStage("GIT_SYNC");
        task.setStartTime(now);
        analysisTaskMapper.insert(task);
        return task;
    }

    private void markProjectSyncing(Long projectId) {
        Project update = new Project();
        update.setId(projectId);
        update.setSyncStatus(SYNCING);
        projectMapper.updateById(update);
    }

    private void finishTask(Long taskId, String status, int progress, String errorMessage) {
        AnalysisTask task = new AnalysisTask();
        task.setId(taskId);
        task.setTaskStatus(status);
        task.setProgress(progress);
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
