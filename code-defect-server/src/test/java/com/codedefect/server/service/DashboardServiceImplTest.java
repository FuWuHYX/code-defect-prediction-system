package com.codedefect.server.service;

import java.time.LocalDate;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.DashboardMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.ProjectMapper;
import com.codedefect.server.service.impl.DashboardServiceImpl;
import com.codedefect.server.vo.DashboardOverviewVO;
import com.codedefect.server.vo.DashboardOverviewVO.DashboardModelVO;
import com.codedefect.server.vo.HighRiskCommitVO;
import com.codedefect.server.vo.PredictionTrendItemVO;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link DashboardServiceImpl} 统计口径测试（不起 Spring 容器）：
 * overview 组装、空数据降级、无默认模型、风险分布、默认模型筛选（多模型不重复计数）、
 * 趋势补 0 与天数越界、高风险列表 limit。
 */
class DashboardServiceImplTest {

    private ProjectMapper projectMapper;
    private CommitInfoMapper commitInfoMapper;
    private ModelInfoMapper modelInfoMapper;
    private DashboardMapper dashboardMapper;
    private FusionModelResolver fusionModelResolver;
    private DashboardServiceImpl service;

    @BeforeEach
    void setUp() {
        projectMapper = mock(ProjectMapper.class);
        commitInfoMapper = mock(CommitInfoMapper.class);
        modelInfoMapper = mock(ModelInfoMapper.class);
        dashboardMapper = mock(DashboardMapper.class);
        fusionModelResolver = mock(FusionModelResolver.class);
        service = new DashboardServiceImpl(
                projectMapper, commitInfoMapper, modelInfoMapper, dashboardMapper,
                fusionModelResolver);
    }

    private ModelInfo fusionModel(Long id) {
        ModelInfo m = new ModelInfo();
        m.setId(id);
        m.setModelName("Final Fusion-XGBoost");
        m.setModelCode("FINAL_FUSION_XGBOOST");
        m.setModelType("FUSION");
        m.setModelVersion("v1");
        m.setStatus(1);
        m.setIsDefault(1);
        m.setF1Score(new java.math.BigDecimal("0.8123"));
        m.setRocAuc(new java.math.BigDecimal("0.8742"));
        return m;
    }

    private Map<String, Object> riskRow(String level, long cnt) {
        Map<String, Object> row = new HashMap<>();
        row.put("risk_level", level);
        row.put("cnt", cnt);
        return row;
    }

    /** 1. overview 正常返回：计数、风险分布、平均概率、模型指标完整组装 */
    @Test
    void overviewAssemblesAllMetrics() {
        when(projectMapper.selectCount(any())).thenReturn(5L);
        when(commitInfoMapper.selectCount(any())).thenReturn(1200L);
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        when(dashboardMapper.countAnalyzedCommits(36L)).thenReturn(300L);
        when(dashboardMapper.selectRiskDistribution(36L)).thenReturn(List.of(
                riskRow("LOW", 180L), riskRow("MEDIUM", 80L), riskRow("HIGH", 40L)));
        when(dashboardMapper.selectAvgDefectProbability(36L)).thenReturn(0.2745);

        DashboardOverviewVO vo = service.getOverview();

        assertEquals(5L, vo.getProjectCount());
        assertEquals(1200L, vo.getCommitCount());
        assertEquals(300L, vo.getAnalyzedCommitCount());
        assertEquals(900L, vo.getUnanalyzedCommitCount());
        assertEquals(180L, vo.getLowRiskCount());
        assertEquals(80L, vo.getMediumRiskCount());
        assertEquals(40L, vo.getHighRiskCount());
        assertEquals(0.2745, vo.getAverageDefectProbability(), 1e-9);
        DashboardModelVO model = vo.getDefaultModel();
        assertNotNull(model);
        assertEquals(36L, model.getModelId());
        assertEquals("FINAL_FUSION_XGBOOST", model.getModelCode());
        assertEquals(0.8123, model.getF1(), 1e-9);
        assertEquals(0.8742, model.getRocAuc(), 1e-9);
    }

    /** 2. 无 prediction_result：分析数/风险全 0，平均概率为 0 而非 null */
    @Test
    void overviewHandlesNoPredictionResult() {
        when(projectMapper.selectCount(any())).thenReturn(2L);
        when(commitInfoMapper.selectCount(any())).thenReturn(10L);
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        when(dashboardMapper.countAnalyzedCommits(36L)).thenReturn(0L);
        when(dashboardMapper.selectRiskDistribution(36L)).thenReturn(List.of());
        when(dashboardMapper.selectAvgDefectProbability(36L)).thenReturn(null);

        DashboardOverviewVO vo = service.getOverview();

        assertEquals(0L, vo.getAnalyzedCommitCount());
        assertEquals(10L, vo.getUnanalyzedCommitCount());
        assertEquals(0L, vo.getLowRiskCount());
        assertEquals(0L, vo.getMediumRiskCount());
        assertEquals(0L, vo.getHighRiskCount());
        assertEquals(0.0, vo.getAverageDefectProbability(), 1e-9);
        assertNotNull(vo.getDefaultModel());
    }

    /** 3. 无默认模型：模型相关指标按 0 降级，defaultModel=null，不触达统计 SQL */
    @Test
    void overviewHandlesNoFusionModel() {
        when(projectMapper.selectCount(any())).thenReturn(1L);
        when(commitInfoMapper.selectCount(any())).thenReturn(8L);
        when(fusionModelResolver.resolveDefault()).thenReturn(null);

        DashboardOverviewVO vo = service.getOverview();

        assertEquals(0L, vo.getAnalyzedCommitCount());
        assertEquals(8L, vo.getUnanalyzedCommitCount());
        assertEquals(0L, vo.getHighRiskCount());
        assertEquals(0.0, vo.getAverageDefectProbability(), 1e-9);
        assertNull(vo.getDefaultModel());
        verify(dashboardMapper, never()).countAnalyzedCommits(any());
        verify(dashboardMapper, never()).selectRiskDistribution(any());
        verify(dashboardMapper, never()).selectAvgDefectProbability(any());
    }

    /** 4. 风险分布正确：只取 LOW/MEDIUM/HIGH 三个键，UNKNOWN 等被忽略 */
    @Test
    void overviewIgnoresUnexpectedRiskLevel() {
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        when(dashboardMapper.countAnalyzedCommits(36L)).thenReturn(5L);
        when(dashboardMapper.selectRiskDistribution(36L)).thenReturn(List.of(
                riskRow("LOW", 2L), riskRow("HIGH", 3L), riskRow("UNKNOWN", 99L)));

        DashboardOverviewVO vo = service.getOverview();

        assertEquals(2L, vo.getLowRiskCount());
        assertEquals(0L, vo.getMediumRiskCount());
        assertEquals(3L, vo.getHighRiskCount());
    }

    /** 5/6. 多模型不重复统计：统计 SQL 全部落在默认模型 id 上 */
    @Test
    void overviewFiltersByDefaultFusionModelOnly() {
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        when(dashboardMapper.countAnalyzedCommits(36L)).thenReturn(7L);
        when(dashboardMapper.selectRiskDistribution(36L)).thenReturn(List.of());
        when(dashboardMapper.selectAvgDefectProbability(36L)).thenReturn(0.5);

        service.getOverview();

        // 所有统计调用都只使用默认模型 id=36，其余模型结果不参与
        verify(dashboardMapper).countAnalyzedCommits(eq(36L));
        verify(dashboardMapper).selectRiskDistribution(eq(36L));
        verify(dashboardMapper).selectAvgDefectProbability(eq(36L));
        ArgumentCaptor<Long> captor = ArgumentCaptor.forClass(Long.class);
        verify(dashboardMapper).selectRiskDistribution(captor.capture());
        assertEquals(36L, captor.getValue());
    }

    /** 7. prediction trend 正确：缺失日期补 0，序列连续 */
    @Test
    void trendFillsMissingDatesWithZero() {
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        LocalDate today = LocalDate.now();
        String d1 = today.minusDays(2).toString();
        String d3 = today.toString();
        when(dashboardMapper.selectPredictionTrend(eq(36L), any(LocalDate.class)))
                .thenReturn(List.of(
                        trendRow(d1, 12L, 3L),
                        trendRow(d3, 5L, 1L)));

        List<PredictionTrendItemVO> trend = service.getPredictionTrend(3);

        assertEquals(3, trend.size());
        assertEquals(d1, trend.get(0).getDate());
        assertEquals(12L, trend.get(0).getTotal());
        assertEquals(3L, trend.get(0).getHighRisk());
        // 中间缺失日期补 0
        assertEquals(today.minusDays(1).toString(), trend.get(1).getDate());
        assertEquals(0L, trend.get(1).getTotal());
        assertEquals(0L, trend.get(1).getHighRisk());
        assertEquals(d3, trend.get(2).getDate());
        assertEquals(5L, trend.get(2).getTotal());
    }

    /** 7b. 天数越界回落默认 30 */
    @Test
    void trendFallsBackOnInvalidDays() {
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        when(dashboardMapper.selectPredictionTrend(eq(36L), any(LocalDate.class)))
                .thenReturn(List.of());

        assertEquals(30, service.getPredictionTrend(200).size());
        assertEquals(30, service.getPredictionTrend(0).size());
        assertEquals(30, service.getPredictionTrend(null).size());
    }

    /** 7c. 无默认模型：仍返回补 0 的连续空序列，不触达统计 SQL */
    @Test
    void trendReturnsZeroSeriesWhenNoModel() {
        when(fusionModelResolver.resolveDefault()).thenReturn(null);

        List<PredictionTrendItemVO> empty = service.getPredictionTrend(7);
        assertEquals(7, empty.size());
        assertTrue(empty.stream().allMatch(i -> i.getTotal() == 0L && i.getHighRisk() == 0L));
        verify(dashboardMapper, never()).selectPredictionTrend(any(), any(LocalDate.class));
    }

    /** 8. high-risk limit 正确：null/越界回落 5，透传默认模型 id */
    @Test
    void highRiskCommitsAppliesLimitAndModelFilter() {
        when(fusionModelResolver.resolveDefault()).thenReturn(fusionModel(36L));
        HighRiskCommitVO row = new HighRiskCommitVO();
        row.setCommitId(62L);
        row.setRiskLevel("HIGH");
        when(dashboardMapper.selectHighRiskCommits(36L, 5)).thenReturn(List.of(row));

        assertEquals(1, service.getHighRiskCommits(null).size());
        assertEquals(1, service.getHighRiskCommits(0).size());
        assertEquals(1, service.getHighRiskCommits(500).size());

        service.getHighRiskCommits(3);
        verify(dashboardMapper).selectHighRiskCommits(eq(36L), eq(3));

        // 无默认模型：直接空列表，不触达统计 SQL
        when(fusionModelResolver.resolveDefault()).thenReturn(null);
        assertTrue(service.getHighRiskCommits(5).isEmpty());
        verify(dashboardMapper, never()).selectHighRiskCommits(isNull(), anyInt());
    }

    private Map<String, Object> trendRow(String date, long total, long highRisk) {
        Map<String, Object> row = new HashMap<>();
        row.put("stat_date", java.sql.Date.valueOf(date));
        row.put("total", total);
        row.put("high_risk", highRisk);
        return row;
    }
}
