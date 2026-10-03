package com.codedefect.server.service;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.codedefect.server.client.EngineFusionTrainClient;
import com.codedefect.server.client.EngineModelClient;
import com.codedefect.server.entity.ModelInfo;
import com.codedefect.server.entity.PredictionResult;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.mapper.CommitInfoMapper;
import com.codedefect.server.mapper.FeatureDataMapper;
import com.codedefect.server.mapper.ModelInfoMapper;
import com.codedefect.server.mapper.PredictionResultMapper;
import com.codedefect.server.mapper.SysOperationLogMapper;
import com.codedefect.server.security.LoginUser;
import com.codedefect.server.service.impl.ModelServiceImpl;
import com.codedefect.server.vo.ModelVO;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import org.springframework.transaction.support.TransactionTemplate;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link ModelServiceImpl} 模型管理闭环测试（不起 Spring 容器）：
 * 激活范围 / 停用与文件校验 / 激活唯一性 / 引用保护删除 / 启停幂等。
 */
class ModelServiceImplTest {

    private CommitInfoMapper commitInfoMapper;
    private FeatureDataMapper featureDataMapper;
    private ModelInfoMapper modelInfoMapper;
    private PredictionResultMapper predictionResultMapper;
    private SysOperationLogMapper sysOperationLogMapper;
    private EngineModelClient engineModelClient;
    private EngineFusionTrainClient engineFusionTrainClient;
    private LabelService labelService;
    private FusionModelResolver fusionModelResolver;
    private ModelServiceImpl service;

    /** 初始化实体列映射缓存，使 LambdaWrapper 在纯单测中可解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MybatisConfiguration configuration = new MybatisConfiguration();
        TableInfoHelper.initTableInfo(new MapperBuilderAssistant(configuration, ""), ModelInfo.class);
        TableInfoHelper.initTableInfo(new MapperBuilderAssistant(configuration, ""), PredictionResult.class);
    }

    @BeforeEach
    void setUp() {
        // 模型管理为 ADMIN 操作；toRichVO 会经 SecurityUtils.isAdmin() 做路径脱敏，
        // 纯单测需显式建立登录上下文
        LoginUser admin = new LoginUser(1L, "admin", LoginUser.ROLE_ADMIN);
        var context = SecurityContextHolder.createEmptyContext();
        context.setAuthentication(
                new UsernamePasswordAuthenticationToken(admin, null, List.of()));
        SecurityContextHolder.setContext(context);

        commitInfoMapper = mock(CommitInfoMapper.class);
        featureDataMapper = mock(FeatureDataMapper.class);
        modelInfoMapper = mock(ModelInfoMapper.class);
        predictionResultMapper = mock(PredictionResultMapper.class);
        sysOperationLogMapper = mock(SysOperationLogMapper.class);
        engineModelClient = mock(EngineModelClient.class);
        engineFusionTrainClient = mock(EngineFusionTrainClient.class);
        labelService = mock(LabelService.class);
        fusionModelResolver = mock(FusionModelResolver.class);
        PlatformTransactionManager txManager = mock(PlatformTransactionManager.class);
        when(txManager.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
        service = new ModelServiceImpl(
                commitInfoMapper, featureDataMapper, modelInfoMapper, predictionResultMapper,
                sysOperationLogMapper,
                engineModelClient, labelService, fusionModelResolver,
                new TransactionTemplate(txManager), engineFusionTrainClient,
                mock(com.codedefect.server.service.OperationLogService.class),
                new com.fasterxml.jackson.databind.ObjectMapper());

        // 默认无预测引用、文件存在；具体用例可覆盖
        when(predictionResultMapper.selectList(any())).thenReturn(List.of());
        when(fusionModelResolver.modelFileExists(any())).thenReturn(true);
    }

    @AfterEach
    void clearSecurityContext() {
        SecurityContextHolder.clearContext();
    }

    // ------------------------- 激活 -------------------------

    @Test
    void activate_shouldRejectIllegalCode() {
        when(modelInfoMapper.selectById(3L)).thenReturn(model(3L, "fusion_model", "FUSION", 1, 1));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.activate(3L));
        assertEquals(400, ex.getCode());
        verify(modelInfoMapper, never()).update(any(), any());
        verify(modelInfoMapper, never()).updateById(any());
    }

    @Test
    void activate_shouldRejectDisabledModel() {
        when(modelInfoMapper.selectById(35L)).thenReturn(
                model(35L, "FINAL_FUSION_LR", "FUSION", 0, 0));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.activate(35L));
        assertEquals(400, ex.getCode());
        assertTrue(ex.getMessage().contains("停用"));
        verify(modelInfoMapper, never()).update(any(), any());
    }

    @Test
    void activate_shouldRejectWhenModelFileMissing() {
        when(modelInfoMapper.selectById(35L)).thenReturn(
                model(35L, "FINAL_FUSION_LR", "FUSION", 0, 1));
        when(fusionModelResolver.modelFileExists(any())).thenReturn(false);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.activate(35L));
        assertEquals(400, ex.getCode());
        assertTrue(ex.getMessage().contains("文件不存在"));
        verify(modelInfoMapper, never()).update(any(), any());
    }

    @Test
    void activate_shouldResetSameScopeDefaultsAndMarkTarget() {
        ModelInfo target = healthyModel(35L, "FINAL_FUSION_LR");
        when(modelInfoMapper.selectById(35L)).thenReturn(target);
        // 激活后 getById 富化：解析器选中 35
        when(fusionModelResolver.resolveDefault()).thenReturn(target);

        ModelVO vo = service.activate(35L);

        // 同范围先统一清零 is_default
        verify(modelInfoMapper).update(eq(null), any(LambdaUpdateWrapper.class));
        // 目标模型置 is_default=1
        ArgumentCaptor<ModelInfo> patchCap = ArgumentCaptor.forClass(ModelInfo.class);
        verify(modelInfoMapper).updateById(patchCap.capture());
        assertEquals(35L, patchCap.getValue().getId());
        assertEquals(1, patchCap.getValue().getIsDefault());
        assertEquals(35L, vo.getId());
    }

    @Test
    void activate_shouldBlockWith412WhenMetricsMissing() {
        // 空指标模型：样本/F1/AUC 全缺失，非 force 激活必须被门禁拦下
        when(modelInfoMapper.selectById(35L))
                .thenReturn(model(35L, "FINAL_FUSION_LR", "FUSION", 0, 1));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.activate(35L));
        assertEquals(412, ex.getCode());
        assertInstanceOf(Map.class, ex.getData());
        Map<?, ?> data = (Map<?, ?>) ex.getData();
        assertEquals(Boolean.TRUE, data.get("requireForce"));
        assertInstanceOf(List.class, data.get("warnings"));
        assertFalse(((List<?>) data.get("warnings")).isEmpty());
        verify(modelInfoMapper, never()).update(any(), any());
        verify(modelInfoMapper, never()).updateById(any());
    }

    @Test
    void activate_shouldBlockWith412WhenAucBelowThreshold() {
        ModelInfo weak = healthyModel(35L, "FINAL_FUSION_XGBOOST");
        weak.setRocAuc(new BigDecimal("0.53")); // 低于 0.60 门禁
        when(modelInfoMapper.selectById(35L)).thenReturn(weak);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.activate(35L));
        assertEquals(412, ex.getCode());
        verify(modelInfoMapper, never()).updateById(any());
    }

    @Test
    void activate_shouldBypassGateWhenForceTrue() {
        ModelInfo target = model(35L, "FINAL_FUSION_LR", "FUSION", 0, 1);
        when(modelInfoMapper.selectById(35L)).thenReturn(target);
        when(fusionModelResolver.resolveDefault()).thenReturn(target);

        // 指标全缺失但 force=true：二次确认后放行，仍正常置 is_default=1
        ModelVO vo = service.activate(35L, true);
        assertEquals(35L, vo.getId());
        verify(modelInfoMapper).update(eq(null), any(LambdaUpdateWrapper.class));
        verify(modelInfoMapper).updateById(any());
    }

    // ------------------------- 启停 -------------------------

    @Test
    void disable_shouldRejectCurrentActiveModel() {
        when(modelInfoMapper.selectById(35L)).thenReturn(
                model(35L, "FINAL_FUSION_LR", "FUSION", 1, 1));
        when(fusionModelResolver.resolveDefault())
                .thenReturn(model(35L, "FINAL_FUSION_LR", "FUSION", 1, 1));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.disable(35L));
        assertEquals(400, ex.getCode());
        assertTrue(ex.getMessage().contains("激活"));
        verify(modelInfoMapper, never()).updateById(any());
    }

    @Test
    void disable_shouldSucceedWhenAnotherModelIsActive() {
        when(modelInfoMapper.selectById(35L)).thenReturn(
                model(35L, "FINAL_FUSION_LR", "FUSION", 1, 1));
        when(fusionModelResolver.resolveDefault())
                .thenReturn(model(36L, "FINAL_FUSION_XGBOOST", "FUSION", 0, 1));

        service.disable(35L);

        ArgumentCaptor<ModelInfo> cap = ArgumentCaptor.forClass(ModelInfo.class);
        verify(modelInfoMapper).updateById(cap.capture());
        assertEquals(35L, cap.getValue().getId());
        assertEquals(0, cap.getValue().getStatus());
    }

    @Test
    void enable_shouldRejectWhenAlreadyEnabled() {
        when(modelInfoMapper.selectById(35L)).thenReturn(
                model(35L, "FINAL_FUSION_LR", "FUSION", 0, 1));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.enable(35L));
        assertEquals(400, ex.getCode());
        verify(modelInfoMapper, never()).updateById(any());
    }

    // ------------------------- 删除 -------------------------

    @Test
    void delete_shouldRejectReferencedModelAndHintDisable() {
        when(modelInfoMapper.selectById(3L)).thenReturn(model(3L, "fusion_model", "FUSION", 1, 0));
        when(fusionModelResolver.resolveDefault()).thenReturn(null);
        when(predictionResultMapper.selectCount(any())).thenReturn(21L);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.delete(3L));
        assertEquals(400, ex.getCode());
        assertTrue(ex.getMessage().contains("引用"));
        assertTrue(ex.getMessage().contains("停用"));
        verify(modelInfoMapper, never()).deleteById(3L);
    }

    @Test
    void delete_shouldRejectCurrentActiveModel() {
        when(modelInfoMapper.selectById(35L)).thenReturn(
                model(35L, "FINAL_FUSION_LR", "FUSION", 1, 1));
        when(fusionModelResolver.resolveDefault())
                .thenReturn(model(35L, "FINAL_FUSION_LR", "FUSION", 1, 1));

        assertThrows(BusinessException.class, () -> service.delete(35L));
        verify(modelInfoMapper, never()).deleteById(35L);
    }

    @Test
    void delete_shouldPhysicallyRemoveWhenNotReferenced() {
        when(modelInfoMapper.selectById(30L)).thenReturn(
                model(30L, "xgboost-code", "BASELINE", 0, 0));
        when(fusionModelResolver.resolveDefault())
                .thenReturn(model(35L, "FINAL_FUSION_LR", "FUSION", 1, 1));
        when(predictionResultMapper.selectCount(any())).thenReturn(0L);

        service.delete(30L);

        verify(modelInfoMapper).deleteById(30L);
    }

    @Test
    void operate_shouldRejectWhenModelNotFound() {
        when(modelInfoMapper.selectById(999L)).thenReturn(null);

        assertEquals(404, assertThrows(BusinessException.class, () -> service.activate(999L)).getCode());
        assertEquals(404, assertThrows(BusinessException.class, () -> service.enable(999L)).getCode());
        assertEquals(404, assertThrows(BusinessException.class, () -> service.disable(999L)).getCode());
        assertEquals(404, assertThrows(BusinessException.class, () -> service.delete(999L)).getCode());
    }

    // ------------------------- Final Fusion Web 化训练 -------------------------

    @Test
    void fusionTrain_startShouldReturnEngineTaskId() {
        when(engineFusionTrainClient.startTrain()).thenReturn("fusion_train_20260101_000000_ab12cd");

        String taskId = service.startFusionTrain();

        assertEquals("fusion_train_20260101_000000_ab12cd", taskId);
        verify(engineFusionTrainClient).startTrain();
    }

    @Test
    void fusionTrain_startFailureShouldWrapBusinessException() {
        when(engineFusionTrainClient.startTrain()).thenThrow(
                new EngineFusionTrainClient.EngineFusionException("训练前校验失败：test 段缺少正样本"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.startFusionTrain());
        assertTrue(ex.getMessage().contains("Final Fusion 训练启动失败"));
        assertTrue(ex.getMessage().contains("test 段缺少正样本"));
    }

    @Test
    void fusionTrain_getTaskShouldMapToVo() {
        EngineFusionTrainClient.EngineFusionTask engineTask =
                new EngineFusionTrainClient.EngineFusionTask(
                        "fusion_train_x", "fusion_train", "RUNNING", "training_lr",
                        25, "训练中",
                        List.of(new EngineFusionTrainClient.Step("validating", "校验", "done"),
                                new EngineFusionTrainClient.Step("training_lr", "训练LR", "running")),
                        java.util.Map.of("labels", java.util.Map.of("positive", 5)),
                        null, "", "2026-01-01 00:00:00", "2026-01-01 00:00:01", null);
        when(engineFusionTrainClient.getTask("fusion_train_x")).thenReturn(engineTask);

        var vo = service.getFusionTrainTask("fusion_train_x");

        assertEquals("fusion_train_x", vo.taskId());
        assertEquals("RUNNING", vo.status());
        assertEquals("training_lr", vo.stage());
        assertEquals(25, vo.percent());
        assertEquals(2, vo.steps().size());
        assertEquals("running", vo.steps().get(1).status());
    }

    @Test
    void fusionTrain_getUnknownTaskShouldReturn404() {
        when(engineFusionTrainClient.getTask(any()))
                .thenThrow(new EngineFusionTrainClient.EngineFusionException("训练任务不存在：x"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.getFusionTrainTask("x"));
        assertEquals(404, ex.getCode());
    }

    @Test
    void fusionTrain_blankTaskIdShouldReject() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.getFusionTrainTask("  "));
        assertEquals(400, ex.getCode());
        verify(engineFusionTrainClient, never()).getTask(any());
    }

    // ------------------------- helpers -------------------------

    private static ModelInfo model(Long id, String code, String type, Integer isDefault, Integer status) {
        ModelInfo info = new ModelInfo();
        info.setId(id);
        info.setModelName(code);
        info.setModelCode(code);
        info.setModelType(type);
        info.setIsDefault(isDefault);
        info.setStatus(status);
        info.setFilePath("models/" + code + "_v1.joblib");
        return info;
    }

    /** 指标达标的 Final Fusion 模型：训练样本 ≥30、F1≥0.01、P/R>0、AUC≥0.60，可直接过门禁 */
    private static ModelInfo healthyModel(Long id, String code) {
        ModelInfo info = model(id, code, "FUSION", 0, 1);
        info.setTrainSamples(120);
        info.setPrecisionScore(new BigDecimal("0.80"));
        info.setRecallScore(new BigDecimal("0.75"));
        info.setF1Score(new BigDecimal("0.77"));
        info.setRocAuc(new BigDecimal("0.88"));
        return info;
    }
}
