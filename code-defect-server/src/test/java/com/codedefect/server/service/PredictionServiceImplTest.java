package com.codedefect.server.service;

import java.util.ArrayList;
import java.util.List;

import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.codedefect.server.client.EngineExplanationClient;
import com.codedefect.server.client.EngineExplanationClient.EngineExplanationException;
import com.codedefect.server.client.EngineExplanationClient.EngineExplanationResult;
import com.codedefect.server.client.EnginePredictionClient;
import com.codedefect.server.client.EnginePredictionClient.EngineContribution;
import com.codedefect.server.client.EnginePredictionClient.EnginePredictionException;
import com.codedefect.server.client.EnginePredictionClient.EnginePredictionResult;
import com.codedefect.server.client.EnginePredictionClient.EngineShap;
import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.entity.PredictionResult;
import com.codedefect.server.entity.ShapResult;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.PredictionResultMapper;
import com.codedefect.server.mapper.ShapResultMapper;
import com.codedefect.server.service.impl.PredictionServiceImpl;
import com.codedefect.server.vo.PredictionShapVO;
import com.codedefect.server.vo.PredictionVO;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.transaction.PlatformTransactionManager;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link PredictionServiceImpl} 业务测试（不起 Spring 容器）：
 * 新增 / 更新 / 唯一键冲突、FAILED 落库、SHAP 失败隔离、Top N 查询、Commit 不存在。
 */
class PredictionServiceImplTest {

    private EnginePredictionClient engineClient;
    private EngineExplanationClient explanationClient;
    private CommitInfoMapper commitMapper;
    private PredictionResultMapper predictionMapper;
    private ShapResultMapper shapMapper;
    private ModelInfoMapper modelInfoMapper;
    private FusionModelResolver fusionModelResolver;
    private PredictionServiceImpl service;

    /** 初始化实体列映射缓存，使 LambdaUpdateWrapper.getSqlSet() 在纯单测中可渲染列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(
                new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, PredictionResult.class);
    }

    @BeforeEach
    void setUp() {
        engineClient = mock(EnginePredictionClient.class);
        explanationClient = mock(EngineExplanationClient.class);
        commitMapper = mock(CommitInfoMapper.class);
        predictionMapper = mock(PredictionResultMapper.class);
        shapMapper = mock(ShapResultMapper.class);
        modelInfoMapper = mock(ModelInfoMapper.class);
        fusionModelResolver = mock(FusionModelResolver.class);
        PlatformTransactionManager txManager = mock(PlatformTransactionManager.class);
        service = new PredictionServiceImpl(
                engineClient, explanationClient, commitMapper, predictionMapper,
                shapMapper, modelInfoMapper, fusionModelResolver, txManager,
                new ObjectMapper());

        when(commitMapper.selectCount(any())).thenReturn(1L);
        when(modelInfoMapper.selectById(eq(36L))).thenReturn(model(36L));
        when(fusionModelResolver.resolveDefault()).thenReturn(model(36L));
        when(shapMapper.selectCount(any())).thenReturn(16L);
    }

    // ---------------------------------------------------------------

    @Test
    void shouldInsertWhenFirstPredictionWith16ShapRows() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        when(predictionMapper.selectOne(any())).thenReturn(null, latest);
        when(engineClient.predict(eq(62L), eq(10))).thenReturn(successResult(62L, 15));
        doAnswer(inv -> {
            ((PredictionResult) inv.getArgument(0)).setId(700L);
            return 1;
        }).when(predictionMapper).insert(any(PredictionResult.class));

        PredictionVO vo = service.predict(62L, 10);

        ArgumentCaptor<PredictionResult> predCap = ArgumentCaptor.forClass(PredictionResult.class);
        verify(predictionMapper, times(1)).insert(predCap.capture());
        verify(predictionMapper, never()).updateById(any());
        assertEquals("SUCCESS", predCap.getValue().getPredictionStatus());
        assertEquals(0, predCap.getValue().getDefectProbability().compareTo(java.math.BigDecimal.valueOf(0.2419)));

        ArgumentCaptor<ShapResult> shapCap = ArgumentCaptor.forClass(ShapResult.class);
        verify(shapMapper, times(16)).insert(shapCap.capture());
        verify(shapMapper, times(1)).delete(any());
        List<ShapResult> rows = shapCap.getAllValues();
        long jitRows = rows.stream().filter(r -> r.getRankNo() > 0).count();
        long semanticRows = rows.stream()
                .filter(r -> "CODEBERT_SEMANTIC_TOTAL".equals(r.getFeatureName())).count();
        assertEquals(15, jitRows);
        assertEquals(1, semanticRows);

        assertEquals(700L, vo.getId());
        assertEquals("SUCCESS", vo.getPredictionStatus());
        assertEquals("SUCCESS", vo.getShapStatus());
    }

    @Test
    void shouldUpdateExistingPredictionInsteadOfDuplicateInsert() {
        PredictionResult existing = predictionRow(700L, 62L, 36L, "SUCCESS");
        when(predictionMapper.selectOne(any())).thenReturn(existing, existing);
        when(engineClient.predict(eq(62L), eq(10))).thenReturn(successResult(62L, 15));

        service.predict(62L, 10);

        verify(predictionMapper, never()).insert(any(PredictionResult.class));
        verify(predictionMapper, times(1)).updateById(any(PredictionResult.class));
        verify(shapMapper, times(1)).delete(any());
        verify(shapMapper, times(16)).insert(any(ShapResult.class));
    }

    @Test
    void shouldRecoverFromDuplicateKeyByUpdatingExistingRow() {
        PredictionResult existing = predictionRow(700L, 62L, 36L, "SUCCESS");
        // 第1次：插入前查询无记录；第2次：冲突后回查命中；第3次：getLatest
        when(predictionMapper.selectOne(any())).thenReturn(null, existing, existing);
        when(engineClient.predict(eq(62L), eq(10))).thenReturn(successResult(62L, 15));
        when(predictionMapper.insert(any(PredictionResult.class)))
                .thenThrow(new DuplicateKeyException("uk_commit_model"));

        service.predict(62L, 10);

        verify(predictionMapper, times(1)).insert(any(PredictionResult.class));
        verify(predictionMapper, times(1)).updateById(any(PredictionResult.class));
    }

    @Test
    void shouldRecordFailedRowWhenEngineUnavailable() {
        when(engineClient.predict(eq(62L), eq(10))).thenThrow(
                new EnginePredictionException("AI 引擎不可用：Connection refused",
                        "ENGINE_UNAVAILABLE"));
        when(predictionMapper.selectOne(any())).thenReturn(null);
        when(modelInfoMapper.selectOne(any())).thenReturn(model(36L));
        doAnswer(inv -> {
            ((PredictionResult) inv.getArgument(0)).setId(701L);
            return 1;
        }).when(predictionMapper).insert(any(PredictionResult.class));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.predict(62L, 10));
        assertTrue(ex.getMessage().contains("AI 引擎预测失败"));

        ArgumentCaptor<PredictionResult> cap = ArgumentCaptor.forClass(PredictionResult.class);
        verify(predictionMapper).insert(cap.capture());
        PredictionResult failed = cap.getValue();
        assertEquals("FAILED", failed.getPredictionStatus());
        // 失败结果不保留任何预测结论字段（避免前端把旧结论当成本次结果展示）
        assertNull(failed.getRiskLevel());
        assertNull(failed.getPredictionLabel());
        assertNull(failed.getDefectProbability());
        assertNull(failed.getNormalProbability());
        assertNull(failed.getInferenceTimeMs());
        assertEquals(36L, failed.getModelId());
        assertTrue(failed.getErrorMessage().contains("Connection refused"));
        verify(shapMapper, times(1)).delete(any());
    }

    @Test
    @SuppressWarnings("unchecked")
    void shouldUpdateFailedRowAndClearStaleFieldsWhenPredictionExisted() {
        PredictionResult existing = predictionRow(700L, 62L, 36L, "SUCCESS");
        existing.setErrorMessage(null);
        when(engineClient.predict(eq(62L), eq(10))).thenThrow(
                new EnginePredictionException("EMBEDDING_ERROR boom", "EMBEDDING_ERROR"));
        when(modelInfoMapper.selectOne(any())).thenReturn(model(36L));
        when(predictionMapper.selectOne(any())).thenReturn(existing);

        assertThrows(BusinessException.class, () -> service.predict(62L, 10));

        verify(predictionMapper, never()).insert(any(PredictionResult.class));
        verify(predictionMapper, times(1)).updateById(any(PredictionResult.class));
        // 显式清空上一次 SUCCESS 残留的预测结论字段（NOT_NULL 策略本身不会置空）
        ArgumentCaptor<LambdaUpdateWrapper> cap = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(predictionMapper, times(1)).update(any(), cap.capture());
        String sqlSet = cap.getValue().getSqlSet();
        assertTrue(sqlSet.contains("prediction_label"));
        assertTrue(sqlSet.contains("defect_probability"));
        assertTrue(sqlSet.contains("normal_probability"));
        assertTrue(sqlSet.contains("risk_level"));
        assertTrue(sqlSet.contains("inference_time_ms"));
        assertTrue(cap.getValue().getParamNameValuePairs().containsValue(null));
        verify(shapMapper, times(1)).delete(any());
    }

    @Test
    void shouldRejectWhenCommitNotExistsWithoutCallingEngine() {
        when(commitMapper.selectCount(any())).thenReturn(0L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.predict(404L, 10));
        assertEquals(404, ex.getCode());
        verifyNoInteractions(engineClient);
        verify(predictionMapper, never()).insert(any(PredictionResult.class));
    }

    @Test
    void shouldNotInsertShapWhenShapBlockFailed() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        when(predictionMapper.selectOne(any())).thenReturn(null, latest);
        when(engineClient.predict(eq(62L), eq(10))).thenReturn(successResultWithFailedShap(62L));
        doAnswer(inv -> {
            ((PredictionResult) inv.getArgument(0)).setId(700L);
            return 1;
        }).when(predictionMapper).insert(any(PredictionResult.class));

        PredictionVO vo = service.predict(62L, 10);

        assertEquals("SUCCESS", vo.getPredictionStatus());
        verify(shapMapper, times(1)).delete(any());
        verify(shapMapper, never()).insert(any(ShapResult.class));
    }

    @Test
    void shouldReturnTopNShapWithSemanticAggregate() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        when(predictionMapper.selectOne(any())).thenReturn(latest);
        List<ShapResult> rows = new ArrayList<>();
        for (int i = 1; i <= 15; i++) {
            ShapResult r = new ShapResult();
            r.setPredictionId(700L);
            r.setFeatureName("f" + i);
            r.setFeatureDisplayName("特征" + i);
            r.setFeatureValue(String.valueOf(i));
            r.setShapValue(0.5 - i * 0.03);
            r.setRankNo(i);
            r.setContribution(i <= 5 ? "RISK" : "SAFE");
            rows.add(r);
        }
        ShapResult semantic = new ShapResult();
        semantic.setPredictionId(700L);
        semantic.setFeatureName("CODEBERT_SEMANTIC_TOTAL");
        semantic.setFeatureDisplayName("CodeBERT 语义贡献（768维聚合）");
        semantic.setShapValue(-0.62);
        semantic.setRankNo(0);
        semantic.setContribution("SAFE");
        rows.add(semantic);
        when(shapMapper.selectList(any())).thenReturn(rows);

        PredictionShapVO vo = service.getShap(62L, 10);

        assertEquals(10, vo.getContributions().size());
        assertEquals(1, vo.getContributions().get(0).getRank());
        assertNotNull(vo.getSemanticFeature());
        assertEquals(-0.62, vo.getSemanticTotalContribution(), 1e-9);
        assertEquals("CODEBERT_SEMANTIC_TOTAL",
                vo.getSemanticFeature().getFeatureName());
        assertEquals("FINAL_FUSION_XGBOOST", vo.getModelCode());
    }

    @Test
    void shouldDeriveShapMetadataFromProbabilityAndAdditivity() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        when(predictionMapper.selectOne(any())).thenReturn(latest);
        List<ShapResult> rows = new ArrayList<>();
        for (int i = 1; i <= 15; i++) {
            ShapResult r = new ShapResult();
            r.setPredictionId(700L);
            r.setFeatureName("f" + i);
            r.setShapValue(0.5 - i * 0.03); // Σ15维 = 3.9
            r.setRankNo(i);
            rows.add(r);
        }
        ShapResult semantic = new ShapResult();
        semantic.setPredictionId(700L);
        semantic.setFeatureName("CODEBERT_SEMANTIC_TOTAL");
        semantic.setShapValue(-0.62);
        semantic.setRankNo(0);
        rows.add(semantic); // Σ全部783维 = 3.9 - 0.62 = 3.28
        when(shapMapper.selectList(any())).thenReturn(rows);

        PredictionShapVO vo = service.getShap(62L, 10);

        assertEquals("TreeExplainer", vo.getExplainerType());
        assertEquals("LOG_ODDS", vo.getValueUnit());
        double p = 0.2419;
        double expectedLogit = Math.log(p / (1 - p));
        assertEquals(expectedLogit, vo.getPredictionValue(), 1e-9);
        assertEquals(expectedLogit - 3.28, vo.getBaseValue(), 1e-9);
        assertEquals(p, vo.getDefectProbability(), 1e-9);
    }

    @Test
    void shouldRejectInvalidTopN() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.predict(62L, 0));
        assertEquals(400, ex.getCode());
    }

    // ---------------------------------------------------------------
    // LLM 解释
    // ---------------------------------------------------------------

    @Test
    @SuppressWarnings("unchecked")
    void shouldGenerateExplanationAndUpdateOnlyLlmColumns() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        PredictionResult after = explainedRow(700L);
        when(predictionMapper.selectOne(any())).thenReturn(latest, after);
        when(predictionMapper.update(eq(null), any(LambdaUpdateWrapper.class))).thenReturn(1);
        when(explanationClient.explain(eq(62L), eq(10), eq(false))).thenReturn(explanationResult());

        PredictionVO vo = service.generateExplanation(62L, 10, false);

        // 返回 VO 携带六段解释
        assertEquals("SUCCESS", vo.getExplanationStatus());
        assertEquals("deepseek", vo.getLlmProvider());
        assertEquals("deepseek-chat", vo.getLlmModel());
        assertEquals("变更摘要", vo.getChangeSummary());
        assertEquals(2, vo.getDefectType().size());
        assertEquals("空指针风险", vo.getDefectType().get(0));
        assertEquals(1, vo.getRiskCode().size());
        assertEquals(2, vo.getModifySuggestion().size());
        assertEquals(2, vo.getTestSuggestion().size());
        // 最终预测结论不被 LLM 修改
        assertEquals(0, vo.getPredictionLabel());
        assertEquals(0.2419, vo.getDefectProbability().doubleValue(), 1e-9);
        assertEquals("LOW", vo.getRiskLevel());

        ArgumentCaptor<LambdaUpdateWrapper> cap = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(predictionMapper, times(1)).update(eq(null), cap.capture());
        verify(predictionMapper, never()).insert(any());
        String sqlSet = cap.getValue().getSqlSet();
        assertTrue(sqlSet.contains("llm_provider"));
        assertTrue(sqlSet.contains("llm_model"));
        assertTrue(sqlSet.contains("change_summary"));
        assertTrue(sqlSet.contains("risk_reason"));
        assertTrue(sqlSet.contains("defect_type"));
        assertTrue(sqlSet.contains("risk_code"));
        assertTrue(sqlSet.contains("modify_suggestion"));
        assertTrue(sqlSet.contains("test_suggestion"));
        assertTrue(sqlSet.contains("llm_raw_response"));
        assertTrue(sqlSet.contains("explanation_status"));
        // set(field, null) 渲染为参数占位符，绑定值为 null（清空历史失败错误）
        assertTrue(sqlSet.contains("explanation_error="));
        assertTrue(cap.getValue().getParamNameValuePairs().containsValue(null));
        // 禁止更新任何预测结论列
        assertFalse(sqlSet.contains("prediction_label"));
        assertFalse(sqlSet.contains("defect_probability"));
        assertFalse(sqlSet.contains("normal_probability"));
        assertFalse(sqlSet.contains("risk_level"));
        assertFalse(sqlSet.contains("prediction_status"));
        assertFalse(sqlSet.contains("inference_time_ms"));
        // LLM 解释链路不得触发重新预测
        verifyNoInteractions(engineClient);
    }

    @Test
    void shouldRejectExplanationWhenPredictionMissing() {
        when(predictionMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.generateExplanation(62L, 10, false));
        assertEquals(404, ex.getCode());
        verify(explanationClient, never()).explain(any(), any(), anyBoolean());
        verify(predictionMapper, never()).update(any(), any());
    }

    @Test
    void shouldRejectExplanationWhenPredictionFailed() {
        when(predictionMapper.selectOne(any()))
                .thenReturn(predictionRow(700L, 62L, 36L, "FAILED"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.generateExplanation(62L, 10, false));
        assertEquals(409, ex.getCode());
        verify(explanationClient, never()).explain(any(), any(), anyBoolean());
    }

    @Test
    @SuppressWarnings("unchecked")
    void shouldRecordFailedExplanationWhenEngineTimesOut() {
        // 旧解释为 SUCCESS（含完整六段内容），本次重新生成失败
        PredictionResult latest = explainedRow(700L);
        when(predictionMapper.selectOne(any())).thenReturn(latest);
        when(predictionMapper.update(eq(null), any(LambdaUpdateWrapper.class))).thenReturn(1);
        when(explanationClient.explain(eq(62L), eq(10), eq(false)))
                .thenThrow(new EngineExplanationException("LLM 调用超时", "LLM_TIMEOUT"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.generateExplanation(62L, 10, false));
        assertEquals(500, ex.getCode());
        assertTrue(ex.getMessage().contains("LLM 调用超时"));

        // FAILED 状态与实际错误落库（REQUIRES_NEW 事务内）
        ArgumentCaptor<LambdaUpdateWrapper> cap = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(predictionMapper, times(1)).update(eq(null), cap.capture());
        String sqlSet = cap.getValue().getSqlSet();
        assertTrue(sqlSet.contains("explanation_status"));
        assertTrue(sqlSet.contains("explanation_error"));
        // 不得触碰 Final Fusion 预测结论列
        assertFalse(sqlSet.contains("prediction_status"));
        assertFalse(sqlSet.contains("risk_level"));
        assertFalse(sqlSet.contains("prediction_label"));
        assertFalse(sqlSet.contains("defect_probability"));
        // 旧解释内容必须全部清空（列被显式 set 为 null）
        assertTrue(sqlSet.contains("llm_provider"));
        assertTrue(sqlSet.contains("llm_model"));
        assertTrue(sqlSet.contains("change_summary"));
        assertTrue(sqlSet.contains("risk_reason"));
        assertTrue(sqlSet.contains("defect_type"));
        assertTrue(sqlSet.contains("risk_code"));
        assertTrue(sqlSet.contains("modify_suggestion"));
        assertTrue(sqlSet.contains("test_suggestion"));
        assertTrue(sqlSet.contains("llm_raw_response"));
        assertTrue(cap.getValue().getParamNameValuePairs().containsValue(null));
        verifyNoInteractions(engineClient);
    }

    @Test
    @SuppressWarnings("unchecked")
    void shouldRegenerateExplanationOnSameRow() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        PredictionResult after = explainedRow(700L);
        when(predictionMapper.selectOne(any())).thenReturn(latest, after, latest, after);
        when(predictionMapper.update(eq(null), any(LambdaUpdateWrapper.class))).thenReturn(1);
        when(explanationClient.explain(eq(62L), eq(10), eq(false))).thenReturn(explanationResult());

        service.generateExplanation(62L, 10, false);
        service.generateExplanation(62L, 10, false);

        // 重复生成：更新同一行两次，绝不新增 prediction_result
        verify(predictionMapper, times(2)).update(eq(null), any(LambdaUpdateWrapper.class));
        verify(predictionMapper, never()).insert(any());
        verify(explanationClient, times(2)).explain(eq(62L), eq(10), eq(false));
    }

    @Test
    void shouldExposeNotGeneratedStatusByDefault() {
        PredictionResult latest = predictionRow(700L, 62L, 36L, "SUCCESS");
        when(predictionMapper.selectOne(any())).thenReturn(latest);

        PredictionVO vo = service.getLatest(62L);

        assertEquals("NOT_GENERATED", vo.getExplanationStatus());
        assertNotNull(vo.getDefectType());
        assertTrue(vo.getDefectType().isEmpty());
    }

    // ---------------------------------------------------------------
    // 测试数据构造
    // ---------------------------------------------------------------

    private ModelInfo model(Long id) {
        ModelInfo m = new ModelInfo();
        m.setId(id);
        m.setModelCode("FINAL_FUSION_XGBOOST");
        m.setModelName("Final Fusion-XGBoost");
        m.setModelVersion("v1");
        m.setModelType("FUSION");
        m.setStatus(1);
        m.setIsDefault(0);
        return m;
    }

    private PredictionResult predictionRow(Long id, Long commitId, Long modelId,
            String status) {
        PredictionResult r = new PredictionResult();
        r.setId(id);
        r.setCommitId(commitId);
        r.setModelId(modelId);
        r.setPredictionLabel(0);
        r.setDefectProbability(java.math.BigDecimal.valueOf(0.2419));
        r.setNormalProbability(java.math.BigDecimal.valueOf(0.7581));
        r.setRiskLevel("LOW");
        r.setThresholdValue(java.math.BigDecimal.valueOf(0.5));
        r.setPredictionStatus(status);
        r.setInferenceTimeMs(41);
        return r;
    }

    private EnginePredictionResult successResult(Long commitId, int jitCount) {
        List<EngineContribution> cs = new ArrayList<>();
        for (int i = 0; i < jitCount; i++) {
            cs.add(new EngineContribution("f" + i, "特征" + i, (double) i,
                    0.1 - i * 0.01, Math.abs(0.1 - i * 0.01),
                    i + 1, i % 2 == 0 ? "RISK" : "SAFE"));
        }
        EngineContribution semantic = new EngineContribution(
                "CODEBERT_SEMANTIC_TOTAL", "CodeBERT 语义贡献（768维聚合）",
                null, -0.62, 0.62, null, "SAFE");
        EngineShap shap = new EngineShap("SUCCESS", "TreeExplainer", "LOG_ODDS",
                -0.2, -1.14, 0.2419, jitCount, cs, -0.62, 0.62,
                semantic, null, null);
        return new EnginePredictionResult(commitId, 36L, "FINAL_FUSION_XGBOOST",
                "v1", "Final Fusion-XGBoost", 0, 0.2419, 0.7581, "LOW",
                0.5, 41, 15, 768, 783, "git", true, 0, shap);
    }

    private EnginePredictionResult successResultWithFailedShap(Long commitId) {
        EngineShap shap = new EngineShap("FAILED", null, null, null, null,
                null, 0, null, null, null, null, "SHAP_ERROR", "boom");
        return new EnginePredictionResult(commitId, 36L, "FINAL_FUSION_XGBOOST",
                "v1", "Final Fusion-XGBoost", 0, 0.2419, 0.7581, "LOW",
                0.5, 41, 15, 768, 783, "git", true, 0, shap);
    }

    /** 已落库 LLM 解释的 prediction_result 行（数组列为 JSON 字符串）。 */
    private PredictionResult explainedRow(Long id) {
        PredictionResult r = predictionRow(id, 62L, 36L, "SUCCESS");
        r.setExplanationStatus("SUCCESS");
        r.setExplanationError(null);
        r.setLlmProvider("deepseek");
        r.setLlmModel("deepseek-chat");
        r.setChangeSummary("变更摘要");
        r.setRiskReason("可能风险说明");
        r.setDefectType("[\"空指针风险\",\"边界条件风险\"]");
        r.setRiskCode("[\"if (user != null) ... else ...\"]");
        r.setModifySuggestion("[\"建议1\",\"建议2\"]");
        r.setTestSuggestion("[\"测试1\",\"测试2\"]");
        return r;
    }

    private EngineExplanationResult explanationResult() {
        return new EngineExplanationResult(
                62L, 36L, "FINAL_FUSION_XGBOOST", "v1", "Final Fusion-XGBoost",
                0, 0.2419, 0.7581, "LOW",
                "变更摘要", "可能风险说明",
                List.of("空指针风险", "边界条件风险"),
                List.of("if (user != null) ... else ..."),
                List.of("建议1", "建议2"),
                List.of("测试1", "测试2"),
                "deepseek", "deepseek-chat", 1820,
                "{\"changeSummary\":\"变更摘要\"}",
                true, "git", false, 512, 1, 1, 10,
                false, null);
    }
}
