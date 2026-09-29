package com.codedefect.server.scan;

import com.codedefect.server.entity.AnalysisTask;
import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.entity.Project;
import com.codedefect.server.entity.SysOperationLog;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.AnalysisTaskMapper;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.scan.impl.ScanServiceImpl;
import com.codedefect.server.service.CommitImportService;
import com.codedefect.server.service.FeatureService;
import com.codedefect.server.service.OperationLogService;
import com.codedefect.server.service.PredictionService;
import com.codedefect.server.service.RepositorySyncService;
import com.codedefect.server.vo.PredictionVO;
import com.codedefect.server.vo.RepositorySyncVO;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.core.task.SyncTaskExecutor;

import java.util.List;
import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ScanServiceImpl} 单元测试：
 * 防重入、无新 Commit 正常 SUCCESS、单条预测失败计数不致命、批次失败隔离。
 * 使用 {@link SyncTaskExecutor} 让异步逻辑在调用线程内同步执行，便于断言。
 */
class ScanServiceImplTest {

    private ProjectMapper projectMapper;
    private AnalysisTaskMapper analysisTaskMapper;
    private CommitInfoMapper commitInfoMapper;
    private RepositorySyncService repositorySyncService;
    private CommitImportService commitImportService;
    private FeatureService featureService;
    private PredictionService predictionService;
    private TaskProgressBus progressBus;
    private OperationLogService operationLogService;
    private ScanServiceImpl scanService;

    private final AtomicLong taskIdSeq = new AtomicLong(100);

    private ScanOperator manualOperator() {
        return new ScanOperator(7L, "alice", "127.0.0.1", "JUnit", ScanOperator.SOURCE_MANUAL);
    }

    private Project syncedProject(Long id) {
        Project project = new Project();
        project.setId(id);
        project.setProjectName("project-" + id);
        project.setLocalPath("./repositories/project-" + id);
        return project;
    }

    private CommitInfo commit(Long id) {
        CommitInfo commit = new CommitInfo();
        commit.setId(id);
        commit.setProjectId(1L);
        return commit;
    }

    @BeforeEach
    void setUp() {
        projectMapper = mock(ProjectMapper.class);
        analysisTaskMapper = mock(AnalysisTaskMapper.class);
        commitInfoMapper = mock(CommitInfoMapper.class);
        repositorySyncService = mock(RepositorySyncService.class);
        commitImportService = mock(CommitImportService.class);
        featureService = mock(FeatureService.class);
        predictionService = mock(PredictionService.class);
        progressBus = mock(TaskProgressBus.class);
        operationLogService = mock(OperationLogService.class);

        // 模拟 MyBatis 自增主键回填
        doAnswer(invocation -> {
            AnalysisTask task = invocation.getArgument(0);
            task.setId(taskIdSeq.incrementAndGet());
            return 1;
        }).when(analysisTaskMapper).insert(any(AnalysisTask.class));

        when(repositorySyncService.sync(any())).thenReturn(
                RepositorySyncVO.builder().operation("PULL").build());

        scanService = new ScanServiceImpl(
                projectMapper, analysisTaskMapper, commitInfoMapper,
                repositorySyncService, commitImportService, featureService,
                predictionService,
                progressBus, operationLogService, new ObjectMapper(),
                new SyncTaskExecutor(), 200);
    }

    @Test
    @DisplayName("TR-4.1 单项目扫描走完全流程：任务 SUCCESS、补预测计数与审计真实")
    void projectScanSuccessFlow() {
        when(projectMapper.selectById(1L)).thenReturn(syncedProject(1L));
        when(analysisTaskMapper.selectCount(any())).thenReturn(0L);
        when(commitImportService.importRecent(eq(1L), any()))
                .thenReturn(new CommitImportService.CommitImportSummary(50, 2, 48));
        when(commitInfoMapper.selectList(any()))
                .thenReturn(List.of(commit(11L), commit(12L)));
        when(predictionService.predict(any(), any())).thenReturn(mock(PredictionVO.class));

        ScanTriggerVO vo = scanService.triggerProjectScan(1L, manualOperator());

        assertNotNull(vo.taskId());
        assertEquals("AUTO_SCAN", vo.taskType());
        assertEquals("RUNNING", vo.taskStatus());

        // 建任务：AUTO_SCAN / RUNNING / created_by=触发用户
        ArgumentCaptor<AnalysisTask> insertCaptor = ArgumentCaptor.forClass(AnalysisTask.class);
        verify(analysisTaskMapper).insert(insertCaptor.capture());
        AnalysisTask created = insertCaptor.getValue();
        assertEquals("AUTO_SCAN", created.getTaskType());
        assertEquals("RUNNING", created.getTaskStatus());
        assertEquals(7L, created.getCreatedBy());

        // 终态：SUCCESS / 100% / 2 条预测成功
        AnalysisTask lastUpdate = lastTaskUpdate();
        assertEquals("SUCCESS", lastUpdate.getTaskStatus());
        assertEquals(100, lastUpdate.getProgress());
        assertEquals(2, lastUpdate.getTotalCommits());
        assertEquals(2, lastUpdate.getProcessedCommits());
        assertEquals(2, lastUpdate.getSuccessCommits());
        assertEquals(0, lastUpdate.getFailedCommits());
        assertEquals("DONE", lastUpdate.getCurrentStage());
        assertNotNull(lastUpdate.getEndTime());

        verify(predictionService, times(2)).predict(any(), any());
        verify(featureService, times(2)).extract(any(), any());

        // 审计：MANUAL_SCAN SUCCESS，参数含 inserted=2 / predicted=2
        ArgumentCaptor<SysOperationLog> logCaptor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService).record(logCaptor.capture());
        SysOperationLog audit = logCaptor.getValue();
        assertEquals("MANUAL_SCAN", audit.getOperation());
        assertEquals("SCAN", audit.getModule());
        assertEquals("SUCCESS", audit.getResultStatus());
        assertEquals(1L, audit.getProjectId());
        assertNotNull(audit.getRequestParams());
        assertEquals(true, audit.getRequestParams().contains("\"inserted\":2"));
        assertEquals(true, audit.getRequestParams().contains("\"predicted\":2"));

        // 防重入锁已释放：再次触发不被拒绝
        assertDoesNotThrow(() -> scanService.triggerProjectScan(1L, manualOperator()));
    }

    @Test
    @DisplayName("TR-4.2 DB 存在 RUNNING 扫描任务时再次触发被拒绝且不建新任务")
    void rejectWhenRunningTaskExists() {
        when(projectMapper.selectById(1L)).thenReturn(syncedProject(1L));
        when(analysisTaskMapper.selectCount(any())).thenReturn(1L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> scanService.triggerProjectScan(1L, manualOperator()));
        assertEquals(409, ex.getCode());
        verify(analysisTaskMapper, never()).insert(any(AnalysisTask.class));
    }

    @Test
    @DisplayName("未同步本地仓库的项目触发扫描返回 400")
    void rejectWhenProjectNotSynced() {
        Project project = new Project();
        project.setId(2L);
        when(projectMapper.selectById(2L)).thenReturn(project);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> scanService.triggerProjectScan(2L, manualOperator()));
        assertEquals(400, ex.getCode());
        verify(analysisTaskMapper, never()).insert(any(AnalysisTask.class));
    }

    @Test
    @DisplayName("TR-4.1 无新 Commit / 无待预测：任务仍 SUCCESS 且 inserted=0")
    void noNewCommitsStillSuccess() {
        when(projectMapper.selectById(1L)).thenReturn(syncedProject(1L));
        when(analysisTaskMapper.selectCount(any())).thenReturn(0L);
        when(commitImportService.importRecent(eq(1L), any()))
                .thenReturn(new CommitImportService.CommitImportSummary(0, 0, 0));
        when(commitInfoMapper.selectList(any())).thenReturn(List.of());

        scanService.triggerProjectScan(1L, manualOperator());

        AnalysisTask lastUpdate = lastTaskUpdate();
        assertEquals("SUCCESS", lastUpdate.getTaskStatus());
        assertEquals(100, lastUpdate.getProgress());
        assertEquals(0, lastUpdate.getTotalCommits());
        assertEquals(0, lastUpdate.getSuccessCommits());

        verify(predictionService, never()).predict(any(), any());
        verify(featureService, never()).extract(any(), any());

        ArgumentCaptor<SysOperationLog> logCaptor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService).record(logCaptor.capture());
        assertEquals(true, logCaptor.getValue().getRequestParams().contains("\"inserted\":0"));
    }

    @Test
    @DisplayName("特征提取失败的 Commit 跳过预测并计入 failed_commits，任务整体仍 SUCCESS")
    void featureFailureSkipsPredictAndCounted() {
        when(projectMapper.selectById(1L)).thenReturn(syncedProject(1L));
        when(analysisTaskMapper.selectCount(any())).thenReturn(0L);
        when(commitImportService.importRecent(eq(1L), any()))
                .thenReturn(new CommitImportService.CommitImportSummary(2, 2, 0));
        when(commitInfoMapper.selectList(any()))
                .thenReturn(List.of(commit(11L), commit(12L)));
        // 11 特征成功 + 预测成功；12 特征提取失败
        when(predictionService.predict(eq(11L), any())).thenReturn(mock(PredictionVO.class));
        org.mockito.Mockito.doThrow(new RuntimeException("engine feature down"))
                .when(featureService).extract(eq(12L), any());

        scanService.triggerProjectScan(1L, manualOperator());

        AnalysisTask lastUpdate = lastTaskUpdate();
        assertEquals("SUCCESS", lastUpdate.getTaskStatus());
        assertEquals(1, lastUpdate.getSuccessCommits());
        assertEquals(1, lastUpdate.getFailedCommits());
        assertEquals(2, lastUpdate.getProcessedCommits());
        verify(featureService, times(2)).extract(any(), any());
        // 特征失败的 12 不允许继续预测
        verify(predictionService, times(1)).predict(any(), any());
        verify(predictionService, never()).predict(eq(12L), any());

        ArgumentCaptor<SysOperationLog> logCaptor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService).record(logCaptor.capture());
        assertEquals(true, logCaptor.getValue().getRequestParams().contains("\"featureFailed\":1"));
    }

    @Test
    @DisplayName("单条 Commit 预测失败只计入 failed_commits，任务整体仍 SUCCESS")
    void predictionFailureCountedNotFatal() {
        when(projectMapper.selectById(1L)).thenReturn(syncedProject(1L));
        when(analysisTaskMapper.selectCount(any())).thenReturn(0L);
        when(commitImportService.importRecent(eq(1L), any()))
                .thenReturn(new CommitImportService.CommitImportSummary(2, 2, 0));
        when(commitInfoMapper.selectList(any()))
                .thenReturn(List.of(commit(11L), commit(12L)));
        when(predictionService.predict(eq(11L), any())).thenReturn(mock(PredictionVO.class));
        when(predictionService.predict(eq(12L), any()))
                .thenThrow(new RuntimeException("engine down"));

        scanService.triggerProjectScan(1L, manualOperator());

        AnalysisTask lastUpdate = lastTaskUpdate();
        assertEquals("SUCCESS", lastUpdate.getTaskStatus());
        assertEquals(1, lastUpdate.getSuccessCommits());
        assertEquals(1, lastUpdate.getFailedCommits());
        assertEquals(2, lastUpdate.getProcessedCommits());
        verify(predictionService, times(2)).predict(any(), any());
    }

    @Test
    @DisplayName("TR-4.3 全量扫描中某项目同步失败：该项目 FAILED，其余项目继续并 SUCCESS")
    void batchScanIsolatesProjectFailure() {
        Project p1 = syncedProject(1L);
        Project p2 = syncedProject(2L);
        when(projectMapper.selectList(any())).thenReturn(List.of(p1, p2));
        when(analysisTaskMapper.selectCount(any())).thenReturn(0L);

        // 项目1同步抛错，项目2正常
        when(repositorySyncService.sync(1L)).thenThrow(new RuntimeException("git error"));
        when(repositorySyncService.sync(2L)).thenReturn(
                RepositorySyncVO.builder().operation("PULL").build());
        when(commitImportService.importRecent(eq(2L), any()))
                .thenReturn(new CommitImportService.CommitImportSummary(0, 0, 0));
        when(commitInfoMapper.selectList(any())).thenReturn(List.of());

        ScanBatchVO batch = scanService.triggerScanAll(manualOperator());
        assertEquals(2, batch.projectCount());

        // 两个项目都建了任务
        verify(analysisTaskMapper, times(2)).insert(any(AnalysisTask.class));

        // 项目1（taskId=101，首个自增值）FAILED，项目2（taskId=102）SUCCESS
        AnalysisTask failedTask = findUpdate(101L);
        AnalysisTask successTask = findUpdate(102L);
        assertEquals("FAILED", failedTask.getTaskStatus());
        assertEquals("GIT_SYNC", failedTask.getCurrentStage());
        assertNotNull(failedTask.getErrorMessage());
        assertEquals("SUCCESS", successTask.getTaskStatus());

        // 项目2走到了导入阶段，项目1没有
        verify(commitImportService).importRecent(eq(2L), any());
        verify(commitImportService, never()).importRecent(eq(1L), any());

        // 审计各一条：FAIL + SUCCESS
        ArgumentCaptor<SysOperationLog> logCaptor = ArgumentCaptor.forClass(SysOperationLog.class);
        verify(operationLogService, times(2)).record(logCaptor.capture());
        List<String> statuses = logCaptor.getAllValues().stream()
                .map(SysOperationLog::getResultStatus).toList();
        assertEquals(true, statuses.contains("FAIL"));
        assertEquals(true, statuses.contains("SUCCESS"));
    }

    /** 取最后一次 updateById 的任务快照 */
    private AnalysisTask lastTaskUpdate() {
        ArgumentCaptor<AnalysisTask> captor = ArgumentCaptor.forClass(AnalysisTask.class);
        verify(analysisTaskMapper, org.mockito.Mockito.atLeastOnce()).updateById(captor.capture());
        List<AnalysisTask> all = captor.getAllValues();
        return all.get(all.size() - 1);
    }

    private AnalysisTask findUpdate(long taskId) {
        ArgumentCaptor<AnalysisTask> captor = ArgumentCaptor.forClass(AnalysisTask.class);
        verify(analysisTaskMapper, org.mockito.Mockito.atLeastOnce()).updateById(captor.capture());
        return captor.getAllValues().stream()
                .filter(t -> taskId == t.getId())
                .reduce((first, second) -> second)
                .orElseThrow(() -> new AssertionError("未找到任务更新 taskId=" + taskId));
    }
}
