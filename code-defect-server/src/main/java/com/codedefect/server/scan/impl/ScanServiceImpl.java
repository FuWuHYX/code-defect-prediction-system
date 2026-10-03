package com.codedefect.server.scan.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.codedefect.server.entity.AnalysisTask;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.AnalysisTaskMapper;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.scan.ScanBatchVO;
import com.codedefect.server.scan.ScanOperator;
import com.codedefect.server.scan.ScanService;
import com.codedefect.server.scan.ScanTriggerVO;
import com.codedefect.server.scan.TaskProgressBus;
import com.codedefect.server.scan.TaskSnapshot;
import com.codedefect.server.service.CommitImportService;
import com.codedefect.server.service.FeatureService;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.service.PredictionService;
import com.codedefect.server.service.RepositorySyncService;
import com.codedefect.server.vo.RepositorySyncVO;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.task.TaskExecutor;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 自动扫描编排实现。
 *
 * <p>
 * 阶段编排（单项目）：GIT_SYNC（复用 {@link RepositorySyncService}）
 * → COMMIT_PARSE（复用 {@link CommitImportService#importRecent} 的 Engine 调用与去重入库）
 * → FEATURE_EXTRACT（逐条调 {@link FeatureService#extract} 生成 15 维 JIT 特征，
 * 引擎预测的前置条件）
 * → COMMIT_PREDICT（逐条调 {@link PredictionService#predict}，单条失败计入
 * failed_commits 不中断）。特征与预测按 Commit 交错推进，进度单调不减。
 * </p>
 *
 * <p>
 * 防重入：内存 {@link AtomicBoolean}（同项目并发拦截）+ 数据库 RUNNING 任务校验
 * （应用重启后孤儿 RUNNING 任务同样拦截）；全量批次另有批次级开关。
 * </p>
 *
 * <p>
 * 隔离性：全量扫描逐项目 try-catch，单项目失败只影响该项目的 AUTO_SCAN 任务
 * （落 FAILED + 审计 FAIL），其余项目继续执行。
 * </p>
 */
@Slf4j
@Service
public class ScanServiceImpl implements ScanService {

    /** analysis_task.task_type：手动 / 定时扫描统一记为 AUTO_SCAN */
    private static final String TASK_TYPE = "AUTO_SCAN";
    private static final String TASK_RUNNING = "RUNNING";
    private static final String TASK_SUCCESS = "SUCCESS";
    private static final String TASK_FAILED = "FAILED";

    private static final String STAGE_SYNC = "GIT_SYNC";
    private static final String STAGE_PARSE = "COMMIT_PARSE";
    private static final String STAGE_FEATURE = "FEATURE_EXTRACT";
    private static final String STAGE_PREDICT = "COMMIT_PREDICT";
    private static final String STAGE_DONE = "DONE";

    /** 阶段进度区间：SYNC 0~10 / PARSE 10~25 / 特征+预测 25~100 */
    private static final int PROGRESS_SYNC_END = 10;
    private static final int PROGRESS_PARSE_END = 25;
    private static final int PROGRESS_PIPELINE_START = 25;
    private static final int PROGRESS_PIPELINE_END = 100;

    private static final int ERROR_MAX_LENGTH = 1000;
    private static final int PARAMS_MAX_LENGTH = 2000;

    /**
     * RUNNING 任务陈旧阈值（分钟）：扫描是重操作，阈值取保守值。
     * 超过此时长仍处于 RUNNING 且无进展（如服务进程被 kill -9、宕机），
     * 在下一次触发时自动判定为 FAILED 并回收，避免项目被永久锁死在 409。
     */
    private static final long STALE_RUNNING_MINUTES = 120L;

    private final ProjectMapper projectMapper;
    private final AnalysisTaskMapper analysisTaskMapper;
    private final CommitInfoMapper commitInfoMapper;
    private final RepositorySyncService repositorySyncService;
    private final CommitImportService commitImportService;
    private final FeatureService featureService;
    private final PredictionService predictionService;
    private final TaskProgressBus progressBus;
    private final OperationLogService operationLogService;
    private final ObjectMapper objectMapper;
    private final TaskExecutor scanTaskExecutor;

    /** 单次扫描单项目补预测上限，来自 app.scan.predict-max-commits */
    private final int predictMaxCommits;

    /** 项目级防重入标志 */
    private final ConcurrentHashMap<Long, AtomicBoolean> projectRunning = new ConcurrentHashMap<>();

    /** 全量批次级防重入标志 */
    private final AtomicBoolean batchRunning = new AtomicBoolean(false);

    public ScanServiceImpl(ProjectMapper projectMapper,
            AnalysisTaskMapper analysisTaskMapper,
            CommitInfoMapper commitInfoMapper,
            RepositorySyncService repositorySyncService,
            CommitImportService commitImportService,
            FeatureService featureService,
            PredictionService predictionService,
            TaskProgressBus progressBus,
            OperationLogService operationLogService,
            ObjectMapper objectMapper,
            @Qualifier("scanTaskExecutor") TaskExecutor scanTaskExecutor,
            @Value("${app.scan.predict-max-commits:200}") int predictMaxCommits) {
        this.projectMapper = projectMapper;
        this.analysisTaskMapper = analysisTaskMapper;
        this.commitInfoMapper = commitInfoMapper;
        this.repositorySyncService = repositorySyncService;
        this.commitImportService = commitImportService;
        this.featureService = featureService;
        this.predictionService = predictionService;
        this.progressBus = progressBus;
        this.operationLogService = operationLogService;
        this.objectMapper = objectMapper;
        this.scanTaskExecutor = scanTaskExecutor;
        this.predictMaxCommits = Math.max(1, predictMaxCommits);
    }

    @Override
    public void runScheduledScanAll() {
        ScanOperator operator = ScanOperator.scheduled();
        if (!batchRunning.compareAndSet(false, true)) {
            log.info("定时自动扫描跳过：已有全量扫描批次在执行");
            return;
        }
        log.info("定时自动扫描开始");
        try {
            doScanAll(operator);
        } finally {
            batchRunning.set(false);
        }
    }

    @Override
    public ScanBatchVO triggerScanAll(ScanOperator operator) {
        List<Project> projects = listScannableProjects();
        if (projects.isEmpty()) {
            throw new BusinessException(400, "没有已同步本地仓库的项目可扫描，请先同步项目仓库");
        }
        if (!batchRunning.compareAndSet(false, true)) {
            throw new BusinessException(409, "已有全量扫描批次在执行，请等待当前批次完成");
        }

        String batchNo = "BATCH-" + System.currentTimeMillis();
        try {
            scanTaskExecutor.execute(() -> {
                try {
                    doScanAll(operator);
                } finally {
                    batchRunning.set(false);
                }
            });
        } catch (RuntimeException e) {
            // 线程池拒绝等情况：释放批次锁并向调用方报错
            batchRunning.set(false);
            log.warn("全量扫描任务提交失败 batchNo={} reason={}", batchNo, e.getMessage());
            throw new BusinessException(500, "扫描任务提交失败，请稍后再试：" + e.getMessage());
        }

        log.info("全量扫描已提交 batchNo={} projectCount={} operator={}",
                batchNo, projects.size(), operator.username());
        return new ScanBatchVO(batchNo, projects.size(), operator.source(),
                "已提交后台异步扫描，共 " + projects.size() + " 个项目");
    }

    @Override
    public ScanTriggerVO triggerProjectScan(Long projectId, ScanOperator operator) {
        if (projectId == null) {
            throw new BusinessException(400, "项目ID不能为空");
        }
        Project project = projectMapper.selectById(projectId);
        if (project == null) {
            throw new BusinessException(404, "项目不存在或已被删除");
        }
        if (!StringUtils.hasText(project.getLocalPath())) {
            throw new BusinessException(400, "项目尚未同步仓库，请先执行「同步仓库」后再扫描");
        }

        acquireProjectOrReject(projectId);
        Long taskId;
        try {
            taskId = createRunningTask(projectId, operator.userId());
        } catch (RuntimeException e) {
            releaseProject(projectId);
            throw e;
        }

        try {
            scanTaskExecutor.execute(() -> {
                try {
                    executeProjectScan(projectId, taskId, operator);
                } finally {
                    releaseProject(projectId);
                }
            });
        } catch (RuntimeException e) {
            releaseProject(projectId);
            markTaskFailed(taskId, projectId, 0, 0, 0, 0, 0, STAGE_SYNC,
                    "扫描任务提交失败：" + e.getMessage());
            writeAudit(operator, taskId, projectId, "FAIL",
                    "扫描任务提交失败：" + e.getMessage(),
                    buildParams(null, 0, 0, 0, 0, 0, 0, 0), 0L);
            throw new BusinessException(500, "扫描任务提交失败，请稍后再试：" + e.getMessage());
        }

        return new ScanTriggerVO(taskId, projectId, TASK_TYPE, TASK_RUNNING, operator.source());
    }

    /**
     * 全量扫描实际执行体：重新查询项目集合，逐项目获取锁、建任务、执行，异常完全隔离。
     */
    private void doScanAll(ScanOperator operator) {
        List<Project> projects = listScannableProjects();
        log.info("全量扫描开始 projectCount={} source={}", projects.size(), operator.source());
        int success = 0;
        int failed = 0;
        int skipped = 0;
        for (Project project : projects) {
            Long projectId = project.getId();
            if (!tryAcquireProject(projectId)) {
                skipped++;
                log.info("全量扫描跳过项目（已有扫描在执行）projectId={}", projectId);
                continue;
            }
            Long taskId = null;
            try {
                taskId = createRunningTask(projectId, operator.userId());
                executeProjectScan(projectId, taskId, operator);
                success++;
            } catch (Exception e) {
                failed++;
                log.error("全量扫描项目执行异常 projectId={} taskId={} reason={}",
                        projectId, taskId, e.getMessage(), e);
            } finally {
                releaseProject(projectId);
            }
        }
        log.info("全量扫描结束 total={} success={} failed={} skipped={}",
                projects.size(), success, failed, skipped);
    }

    /**
     * 单项目扫描执行体（在异步线程中运行）。
     */
    private void executeProjectScan(Long projectId, Long taskId, ScanOperator operator) {
        long start = System.currentTimeMillis();

        int lastProgress = 0;
        String lastStage = STAGE_SYNC;
        int total = 0;
        int processed = 0;
        int successCount = 0;
        int failedCount = 0;
        int featureFailed = 0;
        int fetched = 0;
        int inserted = 0;
        int skippedCommits = 0;
        String syncOperation = null;

        try {
            // 阶段 1：Git 仓库同步（Clone / Pull），复用既有同步服务（其内部另建 SYNC 子任务）
            emit(taskId, projectId, 3, STAGE_SYNC, 0, 0, 0, 0, TASK_RUNNING, null, null);
            RepositorySyncVO syncVO = repositorySyncService.sync(projectId);
            syncOperation = syncVO == null ? null : syncVO.getOperation();
            lastProgress = PROGRESS_SYNC_END;
            emit(taskId, projectId, lastProgress, STAGE_PARSE, 0, 0, 0, 0, TASK_RUNNING, null, null);

            // 阶段 2：增量解析最近 Commit（不另建任务，进度映射到 10~25 区间）
            CommitImportService.CommitImportSummary summary = commitImportService.importRecent(
                    projectId,
                    (percent, message) -> emit(taskId, projectId,
                            mapParseProgress(percent), STAGE_PARSE,
                            0, 0, 0, 0, TASK_RUNNING, null, null));
            fetched = summary.fetched();
            inserted = summary.inserted();
            skippedCommits = summary.skipped();
            lastProgress = PROGRESS_PARSE_END;

            // 阶段 3+4：对尚无成功预测的 Commit，逐条先提特征（Engine 预测的前置条件）再预测。
            // 特征与预测各占一个微步，进度在 25~100 区间单调推进；单条任一环节失败均计入
            // failed_commits 且不中断，FAILED 预测下次扫描会被重新选中重试。
            List<CommitInfo> pending = listUnpredictedCommits(projectId);
            total = pending.size();
            processed = 0;
            successCount = 0;
            failedCount = 0;
            featureFailed = 0;
            lastStage = STAGE_FEATURE;
            emit(taskId, projectId, PROGRESS_PIPELINE_START, STAGE_FEATURE,
                    total, 0, 0, 0, TASK_RUNNING, null, null);

            for (int i = 0; i < pending.size(); i++) {
                CommitInfo commit = pending.get(i);

                // 微步 a：特征提取
                int featureProgress = pipelineProgress(2 * i, 2 * total);
                emit(taskId, projectId, featureProgress, STAGE_FEATURE,
                        total, processed, successCount, failedCount, TASK_RUNNING, null, null);
                boolean featureOk = true;
                try {
                    featureService.extract(commit.getId(), null);
                } catch (Exception e) {
                    featureOk = false;
                    featureFailed++;
                    failedCount++;
                    log.warn("自动扫描特征提取失败 projectId={} commitId={} reason={}",
                            projectId, commit.getId(), e.getMessage());
                }

                // 微步 b：缺陷预测（特征失败则跳过，下轮扫描重试该 Commit）
                if (featureOk) {
                    lastStage = STAGE_PREDICT;
                    try {
                        predictionService.predict(commit.getId(), null);
                        successCount++;
                    } catch (Exception e) {
                        failedCount++;
                        log.warn("自动扫描补预测失败 projectId={} commitId={} reason={}",
                                projectId, commit.getId(), e.getMessage());
                    }
                }
                processed++;
                lastProgress = pipelineProgress(2 * i + 1, 2 * total);
                emit(taskId, projectId, lastProgress, STAGE_PREDICT,
                        total, processed, successCount, failedCount, TASK_RUNNING, null, null);
                lastStage = STAGE_FEATURE;
            }

            // 终态：部分 Commit 处理失败仍记 SUCCESS（计数真实可见），仅阶段级异常才 FAILED
            lastStage = STAGE_DONE;
            lastProgress = PROGRESS_PIPELINE_END;
            emit(taskId, projectId, PROGRESS_PIPELINE_END, STAGE_DONE,
                    total, processed, successCount, failedCount, TASK_SUCCESS, null, LocalDateTime.now());

            long cost = System.currentTimeMillis() - start;
            writeAudit(operator, taskId, projectId, "SUCCESS", null,
                    buildParams(syncOperation, fetched, inserted, skippedCommits,
                            total, successCount, failedCount, featureFailed),
                    cost);
            log.info("自动扫描完成 projectId={} taskId={} inserted={} predicted={}/{} failed={} featureFailed={} costMs={}",
                    projectId, taskId, inserted, successCount, total, failedCount,
                    featureFailed, cost);
        } catch (Exception e) {
            String reason = truncate(e.getMessage());
            log.warn("自动扫描失败 projectId={} taskId={} stage={} reason={}",
                    projectId, taskId, lastStage, reason);
            markTaskFailed(taskId, projectId, lastProgress, total, processed, successCount, failedCount,
                    lastStage, reason);
            long cost = System.currentTimeMillis() - start;
            writeAudit(operator, taskId, projectId, "FAIL", reason,
                    buildParams(syncOperation, fetched, inserted, skippedCommits,
                            total, successCount, failedCount, featureFailed),
                    cost);
        }
    }

    /**
     * 特征/预测流水线微步进进度映射，steps 为 0 时直接视为 100%。
     */
    private int pipelineProgress(int doneSteps, int totalSteps) {
        if (totalSteps <= 0) {
            return PROGRESS_PIPELINE_END;
        }
        int clamped = Math.max(0, Math.min(totalSteps, doneSteps));
        return PROGRESS_PIPELINE_START + (int) Math.round(
                (double) (PROGRESS_PIPELINE_END - PROGRESS_PIPELINE_START) * clamped / totalSteps);
    }

    /**
     * 查询项目下尚无「成功预测」结果的 Commit（按提交时间升序，限制单次上限）。
     * 仅排除 prediction_status=SUCCESS 的记录，因此历史 FAILED 结果会被重新选中重试；
     * 成功预测本身按 commit+model 幂等 upsert，不会产生重复结果。
     */
    private List<CommitInfo> listUnpredictedCommits(Long projectId) {
        LambdaQueryWrapper<CommitInfo> wrapper = new LambdaQueryWrapper<CommitInfo>()
                .eq(CommitInfo::getProjectId, projectId)
                .notInSql(CommitInfo::getId,
                        "SELECT DISTINCT commit_id FROM prediction_result "
                                + "WHERE prediction_status = 'SUCCESS'")
                .orderByAsc(CommitInfo::getCommitTime);
        // predictMaxCommits 为经校验的正整数配置值，拼接安全
        wrapper.last("LIMIT " + predictMaxCommits);
        return commitInfoMapper.selectList(wrapper);
    }

    private List<Project> listScannableProjects() {
        return projectMapper.selectList(new LambdaQueryWrapper<Project>()
                .isNotNull(Project::getLocalPath)
                .ne(Project::getLocalPath, "")
                .orderByAsc(Project::getId));
    }

    /**
     * 持久化任务进度并发布 SSE 快照（同一发布点，保证库内状态与推送一致）。
     */
    private void emit(Long taskId, Long projectId, int progress, String stage,
            int total, int processed, int success, int failed,
            String status, String errorMessage, LocalDateTime endTime) {
        AnalysisTask update = new AnalysisTask();
        update.setId(taskId);
        update.setTaskStatus(status);
        update.setProgress(progress);
        update.setCurrentStage(stage);
        update.setTotalCommits(total);
        update.setProcessedCommits(processed);
        update.setSuccessCommits(success);
        update.setFailedCommits(failed);
        if (errorMessage != null) {
            update.setErrorMessage(errorMessage);
        }
        if (endTime != null) {
            update.setEndTime(endTime);
        }
        analysisTaskMapper.updateById(update);

        progressBus.publish(new TaskSnapshot(
                taskId, projectId, TASK_TYPE, status, progress,
                total, processed, success, failed,
                stage, errorMessage, null, endTime, LocalDateTime.now()));
    }

    private void markTaskFailed(Long taskId, Long projectId, int progress, int total,
            int processed, int success, int failed,
            String stage, String reason) {
        emit(taskId, projectId, progress, stage, total, processed, success, failed,
                TASK_FAILED, reason, LocalDateTime.now());
    }

    private int mapParseProgress(int parsePercent) {
        int clamped = Math.max(0, Math.min(100, parsePercent));
        return PROGRESS_SYNC_END + (int) Math.round(
                (PROGRESS_PARSE_END - PROGRESS_SYNC_END) * clamped / 100.0);
    }

    private Long createRunningTask(Long projectId, Long userId) {
        AnalysisTask task = new AnalysisTask();
        task.setProjectId(projectId);
        // 定时调度 userId=null，外键 ON DELETE SET NULL，语义即「系统发起」
        task.setCreatedBy(userId);
        task.setTaskNo("SCAN-" + projectId + "-" + System.currentTimeMillis());
        task.setTaskType(TASK_TYPE);
        task.setTaskStatus(TASK_RUNNING);
        task.setProgress(0);
        task.setTotalCommits(0);
        task.setProcessedCommits(0);
        task.setSuccessCommits(0);
        task.setFailedCommits(0);
        task.setCurrentStage(STAGE_SYNC);
        task.setStartTime(LocalDateTime.now());
        analysisTaskMapper.insert(task);
        return task.getId();
    }

    /**
     * 防重入：数据库 RUNNING 任务优先（覆盖应用重启场景），其次进程内原子标志。
     *
     * @throws BusinessException 409 当项目已有扫描在执行
     */
    private void acquireProjectOrReject(Long projectId) {
        reclaimStaleRunningTasks(projectId);
        if (hasRunningTask(projectId)) {
            throw new BusinessException(409, "该项目已有扫描任务在执行，请等待完成后再试");
        }
        AtomicBoolean flag = projectRunning.computeIfAbsent(projectId, key -> new AtomicBoolean());
        if (!flag.compareAndSet(false, true)) {
            throw new BusinessException(409, "该项目扫描正在处理中，请勿重复触发");
        }
    }

    /**
     * 全量扫描内部使用的非阻塞获取：DB 有 RUNNING 或标志被占用均返回 false 跳过。
     */
    private boolean tryAcquireProject(Long projectId) {
        reclaimStaleRunningTasks(projectId);
        if (hasRunningTask(projectId)) {
            return false;
        }
        AtomicBoolean flag = projectRunning.computeIfAbsent(projectId, key -> new AtomicBoolean());
        return flag.compareAndSet(false, true);
    }

    /**
     * 陈旧 RUNNING 任务回收：服务进程被 kill -9 / 宕机后，内存原子标志随 JVM
     * 消失，但 analysis_task 中的 RUNNING 行会永久残留，导致项目一直 409。
     * 这里把 startTime 早于陈旧阈值的 RUNNING 任务判定为 FAILED（仅结束状态字段，
     * 不动进度计数），使后续触发可以正常获取。正常执行中的任务不会超过该阈值。
     */
    private void reclaimStaleRunningTasks(Long projectId) {
        LocalDateTime threshold = LocalDateTime.now().minusMinutes(STALE_RUNNING_MINUTES);
        List<AnalysisTask> stale = analysisTaskMapper.selectList(new LambdaQueryWrapper<AnalysisTask>()
                .eq(AnalysisTask::getProjectId, projectId)
                .eq(AnalysisTask::getTaskType, TASK_TYPE)
                .eq(AnalysisTask::getTaskStatus, TASK_RUNNING)
                .lt(AnalysisTask::getStartTime, threshold));
        for (AnalysisTask task : stale) {
            AnalysisTask update = new AnalysisTask();
            update.setId(task.getId());
            update.setTaskStatus(TASK_FAILED);
            update.setErrorMessage("任务超过 " + STALE_RUNNING_MINUTES
                    + " 分钟仍处于执行中，判定为服务异常中断（如进程被强制结束），已自动回收");
            update.setEndTime(LocalDateTime.now());
            analysisTaskMapper.updateById(update);
            log.warn("回收陈旧扫描任务 taskId={} projectId={} startTime={}",
                    task.getId(), projectId, task.getStartTime());
        }
    }

    private boolean hasRunningTask(Long projectId) {
        Long count = analysisTaskMapper.selectCount(new LambdaQueryWrapper<AnalysisTask>()
                .eq(AnalysisTask::getProjectId, projectId)
                .eq(AnalysisTask::getTaskType, TASK_TYPE)
                .eq(AnalysisTask::getTaskStatus, TASK_RUNNING));
        return count != null && count > 0;
    }

    private void releaseProject(Long projectId) {
        AtomicBoolean flag = projectRunning.get(projectId);
        if (flag != null) {
            flag.set(false);
        }
    }

    /**
     * 扫描完成 / 失败显式写审计（异步线程无请求上下文，故不用 AOP 注解）。
     */
    private void writeAudit(ScanOperator operator, Long taskId, Long projectId,
            String resultStatus, String errorMsg, String params, long costMs) {
        try {
            SysOperationLog entity = new SysOperationLog();
            entity.setUserId(operator.userId());
            entity.setUsername(StringUtils.hasText(operator.username()) ? operator.username() : "system");
            entity.setOperation(operator.isScheduled() ? "AUTO_SCAN" : "MANUAL_SCAN");
            entity.setModule("SCAN");
            entity.setProjectId(projectId);
            entity.setBizId(String.valueOf(taskId));
            entity.setRequestMethod(operator.isScheduled() ? "SCHEDULED" : "ASYNC");
            entity.setRequestParams(params);
            entity.setResultStatus(resultStatus);
            // 成功记录错误信息必须为 NULL（前端按 null 显示「无」），不能把 null 兜成「未知错误」
            entity.setErrorMsg(errorMsg == null ? null : truncate(errorMsg, 2000));
            entity.setIp(operator.ip());
            entity.setUserAgent(operator.userAgent());
            entity.setCostMs(costMs);
            entity.setOperationTime(LocalDateTime.now());
            operationLogService.record(entity);
        } catch (Exception e) {
            log.warn("扫描审计日志落库失败 taskId={} reason={}", taskId, e.getMessage());
        }
    }

    private String buildParams(String syncOperation, int fetched, int inserted, int skipped,
            int predictTotal, int predicted, int predictFailed, int featureFailed) {
        try {
            Map<String, Object> params = new LinkedHashMap<>();
            params.put("triggerType", "auto-scan");
            if (syncOperation != null) {
                params.put("syncOperation", syncOperation);
            }
            params.put("fetched", fetched);
            params.put("inserted", inserted);
            params.put("skipped", skipped);
            params.put("predictTotal", predictTotal);
            params.put("predicted", predicted);
            params.put("predictFailed", predictFailed);
            params.put("featureFailed", featureFailed);
            String json = objectMapper.writeValueAsString(params);
            return json.length() <= PARAMS_MAX_LENGTH ? json : json.substring(0, PARAMS_MAX_LENGTH);
        } catch (Exception e) {
            return null;
        }
    }

    private String truncate(String text) {
        return truncate(text, ERROR_MAX_LENGTH);
    }

    private String truncate(String text, int maxLength) {
        if (text == null) {
            return "未知错误";
        }
        return text.length() <= maxLength ? text : text.substring(0, maxLength);
    }
}
