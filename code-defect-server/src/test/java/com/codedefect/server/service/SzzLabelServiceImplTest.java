package com.codedefect.server.service;

import java.util.List;
import java.util.Map;

import com.codedefect.server.client.EngineSzzClient;
import com.codedefect.server.dto.SzzApplyRequestDTO;
import com.codedefect.server.dto.SzzRunRequestDTO;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.impl.SzzLabelServiceImpl;
import com.codedefect.server.vo.SzzApplyResultVO;
import com.codedefect.server.vo.SzzStartVO;
import com.codedefect.server.vo.SzzTaskVO;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link SzzLabelServiceImpl} 纯 Mockito 单测：
 * 重点验证每个入口都先过 DataScope 归属校验、参数校验与引擎响应转换。
 */
class SzzLabelServiceImplTest {

    private DataScopeService dataScopeService;
    private EngineSzzClient engineSzzClient;
    private SzzLabelServiceImpl service;

    @BeforeEach
    void setUp() {
        dataScopeService = mock(DataScopeService.class);
        engineSzzClient = mock(EngineSzzClient.class);
        service = new SzzLabelServiceImpl(dataScopeService, engineSzzClient);
    }

    // ---------------- 启动 SZZ 分析 ----------------

    @Test
    void startRunShouldCheckProjectAccessBeforeCallingEngine() {
        SzzRunRequestDTO req = new SzzRunRequestDTO(2L, 50, "LOW", null, null, false);
        doThrow(new BusinessException(403, "无权访问该项目"))
                .when(dataScopeService).requireProjectAccess(2L);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.startRun(req));
        assertEquals(403, ex.getCode());
        verify(engineSzzClient, never()).startTask(any());
    }

    @Test
    void startRunShouldReturnTaskIdAfterPrecheck() {
        SzzRunRequestDTO req = new SzzRunRequestDTO(3L, 20, "MEDIUM", "2024-01-01", null, true);
        when(engineSzzClient.startTask(req)).thenReturn("szz_task_1");

        SzzStartVO vo = service.startRun(req);
        assertEquals(3L, vo.getProjectId());
        assertEquals("szz_task_1", vo.getTaskId());
        verify(dataScopeService).requireProjectAccess(3L);
    }

    @Test
    void startRunShouldRejectBlankProjectId() {
        SzzRunRequestDTO req = new SzzRunRequestDTO(null, 20, "LOW", null, null, false);
        BusinessException ex = assertThrows(BusinessException.class, () -> service.startRun(req));
        assertEquals(400, ex.getCode());
        verify(dataScopeService, never()).requireProjectAccess(any());
    }

    @Test
    void startRunShouldConvertEngine409ToBusinessException() {
        SzzRunRequestDTO req = new SzzRunRequestDTO(3L, null, "LOW", null, null, false);
        when(engineSzzClient.startTask(req))
                .thenThrow(new EngineSzzClient.EngineSzzException(
                        "该项目已有 SZZ 分析任务在执行中", null, 409));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.startRun(req));
        assertEquals(409, ex.getCode());
        assertEquals("该项目已有 SZZ 分析任务在执行中", ex.getMessage());
    }

    // ---------------- 任务进度 ----------------

    @Test
    void getTaskShouldMapEngineSnapshot() {
        EngineSzzClient.EngineSzzTask engine = new EngineSzzClient.EngineSzzTask(
                "szz_1", "szz", "RUNNING", "running_szz", 45, "git blame 中",
                List.of(new EngineSzzClient.Step("running", "SZZ 执行", "PROCESSING")),
                Map.of("processedFixCommits", 3), null, null,
                "2026-09-29T00:00:00", "2026-09-29T00:01:00", null);
        when(engineSzzClient.getTask("szz_1")).thenReturn(engine);

        SzzTaskVO vo = service.getTask("szz_1");
        assertEquals("szz_1", vo.taskId());
        assertEquals("RUNNING", vo.status());
        assertEquals(45, vo.percent());
        assertEquals(1, vo.steps().size());
        assertEquals("SZZ 执行", vo.steps().get(0).label());
    }

    @Test
    void getTaskShouldReturn404WhenEngineTaskMissing() {
        when(engineSzzClient.getTask("missing"))
                .thenThrow(new EngineSzzClient.EngineSzzException("SZZ 任务不存在：missing", null, 404));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.getTask("missing"));
        assertEquals(404, ex.getCode());
    }

    // ---------------- 候选 / 统计 ----------------

    @Test
    void listCandidatesShouldRequireProjectAccess() {
        doThrow(new BusinessException(403, "无权访问该项目"))
                .when(dataScopeService).requireProjectAccess(9L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.listCandidates(9L, "HIGH", "ALL", "", 1, 20, 20));
        assertEquals(403, ex.getCode());
        verify(engineSzzClient, never())
                .getCandidates(any(), any(), any(), any(), anyInt(), anyInt(), anyInt());
    }

    @Test
    void listCandidatesShouldPassFiltersAndPagingToEngine() {
        Map<String, Object> payload = Map.of("total", 2, "candidates", List.of());
        when(engineSzzClient.getCandidates(3L, "HIGH", "ACCEPT", "pet", 2, 50, 30))
                .thenReturn(payload);

        assertEquals(payload,
                service.listCandidates(3L, "HIGH", "ACCEPT", "pet", 2, 50, 30));
    }

    @Test
    void listCandidatesShouldRejectIllegalPaging() {
        assertEquals(400, assertThrows(BusinessException.class,
                () -> service.listCandidates(3L, "ALL", "ALL", "", 0, 20, 20)).getCode());
        assertEquals(400, assertThrows(BusinessException.class,
                () -> service.listCandidates(3L, "ALL", "ALL", "", 1, 201, 20)).getCode());
        assertEquals(400, assertThrows(BusinessException.class,
                () -> service.listCandidates(3L, "ALL", "ALL", "", 1, 20, 0)).getCode());
        verify(engineSzzClient, never())
                .getCandidates(any(), any(), any(), any(), anyInt(), anyInt(), anyInt());
    }

    @Test
    void labelStatsShouldRequireProjectAccessWhenScoped() {
        doThrow(new BusinessException(403, "无权访问该项目"))
                .when(dataScopeService).requireProjectAccess(8L);

        assertThrows(BusinessException.class, () -> service.labelStats(8L));
        verify(engineSzzClient, never()).getLabelStats(any());
    }

    @Test
    void labelStatsShouldCallEngineWithoutProjectWhenNullForAdmin() {
        // 全局统计跨项目聚合，仅 ADMIN（visibleProjectIds()==null）可访问
        when(dataScopeService.visibleProjectIds()).thenReturn(null);
        Map<String, Object> stats = Map.of("total", 500);
        when(engineSzzClient.getLabelStats(null)).thenReturn(stats);
        assertEquals(stats, service.labelStats(null));
    }

    @Test
    void labelStatsShouldRejectGlobalStatsForScopedUser() {
        // 普通用户 visibleProjectIds() 为非空集合 → 拒绝全局统计，不触达引擎
        when(dataScopeService.visibleProjectIds()).thenReturn(List.of(2L, 3L));
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.labelStats(null));
        assertEquals(403, ex.getCode());
        verify(engineSzzClient, never()).getLabelStats(any());
    }

    // ---------------- 审核保存 / 写回 ----------------

    @Test
    void applyShouldRequireProjectAccess() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(2L, "apply",
                List.of(new SzzApplyRequestDTO.SzzDecisionDTO(103L, "ACCEPT", null)));
        doThrow(new BusinessException(403, "无权访问该项目"))
                .when(dataScopeService).requireProjectAccess(2L);

        assertThrows(BusinessException.class, () -> service.apply(req));
        verify(engineSzzClient, never()).apply(any());
    }

    @Test
    void applyShouldRejectEmptyDecisions() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(3L, "apply", List.of());
        BusinessException ex = assertThrows(BusinessException.class, () -> service.apply(req));
        assertEquals(400, ex.getCode());
        verify(engineSzzClient, never()).apply(any());
    }

    @Test
    void applyShouldRejectIllegalDecisionValue() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(3L, "apply",
                List.of(new SzzApplyRequestDTO.SzzDecisionDTO(103L, "MAYBE", null)));
        BusinessException ex = assertThrows(BusinessException.class, () -> service.apply(req));
        assertEquals(400, ex.getCode());
        verify(engineSzzClient, never()).apply(any());
    }

    @Test
    void applyShouldRejectIllegalMode() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(3L, "write",
                List.of(new SzzApplyRequestDTO.SzzDecisionDTO(103L, "ACCEPT", null)));
        BusinessException ex = assertThrows(BusinessException.class, () -> service.apply(req));
        assertEquals(400, ex.getCode());
        verify(engineSzzClient, never()).apply(any());
    }

    @Test
    void applyReviewShouldReturnTypedVoWithProjectId() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(3L, "review",
                List.of(new SzzApplyRequestDTO.SzzDecisionDTO(103L, "ACCEPT", "确认")));
        Map<String, Object> payload = new java.util.HashMap<>();
        payload.put("mode", "review");
        payload.put("accepted", 1);
        payload.put("rejected", 0);
        payload.put("wouldWrite", 1);
        payload.put("skipped", List.of());
        payload.put("errors", List.of());
        payload.put("labelStats", Map.of("SZZ", 0));
        when(engineSzzClient.apply(req)).thenReturn(payload);

        SzzApplyResultVO result = service.apply(req);
        assertEquals(3L, result.getProjectId());
        assertEquals("review", result.getMode());
        assertEquals(1, result.getAccepted());
        assertEquals(1, result.getWouldWrite());
        // getProjectId() 存在即满足审计切面反射约定（上面已直接调用验证）
    }

    @Test
    void applyWriteShouldConvertEngineGuardError() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(3L, "apply",
                List.of(new SzzApplyRequestDTO.SzzDecisionDTO(777L, "ACCEPT", null)));
        when(engineSzzClient.apply(req))
                .thenThrow(new EngineSzzClient.EngineSzzException("存在不属于本次候选集的 Commit", null, 400));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.apply(req));
        assertEquals(400, ex.getCode());
        assertEquals("存在不属于本次候选集的 Commit", ex.getMessage());
    }

    @Test
    void applyShouldDefaultModeToApply() {
        SzzApplyRequestDTO req = new SzzApplyRequestDTO(3L, null,
                List.of(new SzzApplyRequestDTO.SzzDecisionDTO(103L, "REJECT", null)));
        when(engineSzzClient.apply(any())).thenReturn(Map.of("mode", "apply"));

        service.apply(req);
        verify(engineSzzClient).apply(eq(req));
    }
}
