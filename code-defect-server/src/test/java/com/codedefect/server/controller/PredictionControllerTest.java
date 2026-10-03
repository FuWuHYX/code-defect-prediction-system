package com.codedefect.server.controller;

import com.codedefect.server.entity.CommitInfo;
import com.codedefect.server.exception.BusinessException;
import com.codedefect.server.service.PredictionService;
import com.codedefect.server.exception.GlobalExceptionHandler;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.vo.PredictionShapVO;
import com.codedefect.server.vo.PredictionVO;
import com.codedefect.server.vo.ShapContributionVO;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;

import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * {@link PredictionController} 轻量 Web 层测试（不启动容器 / 不加载 Security）。
 * 数据范围服务 {@link DataScopeService} 以 mock 放行（默认视为可访问）。
 */
class PredictionControllerTest {

    private final PredictionService predictionService = mock(PredictionService.class);
    private final DataScopeService dataScopeService = mock(DataScopeService.class);
    private final MockMvc mockMvc = MockMvcBuilders
            .standaloneSetup(new PredictionController(predictionService, dataScopeService))
            .setControllerAdvice(new GlobalExceptionHandler())
            .build();

    @BeforeEach
    void setUp() {
        // 默认所有 commitId 归属校验通过
        when(dataScopeService.requireCommitAccess(anyLong())).thenReturn(new CommitInfo());
    }

    @Test
    void shouldReturnPredictionOnPost() throws Exception {
        PredictionVO vo = new PredictionVO();
        vo.setId(700L);
        vo.setCommitId(62L);
        vo.setModelId(36L);
        vo.setModelCode("FINAL_FUSION_XGBOOST");
        vo.setModelVersion("v1");
        vo.setPredictionLabel(0);
        vo.setPredictionStatus("SUCCESS");
        vo.setRiskLevel("LOW");
        vo.setShapStatus("SUCCESS");
        when(predictionService.predict(eq(62L), eq(10))).thenReturn(vo);

        mockMvc.perform(post("/api/predictions/62"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.id").value(700))
                .andExpect(jsonPath("$.data.modelCode").value("FINAL_FUSION_XGBOOST"))
                .andExpect(jsonPath("$.data.predictionStatus").value("SUCCESS"))
                .andExpect(jsonPath("$.data.shapStatus").value("SUCCESS"));
    }

    @Test
    void shouldReturnShapTopNOnGet() throws Exception {
        ShapContributionVO c = new ShapContributionVO();
        c.setFeatureName("la");
        c.setFeatureDisplayName("新增代码行数");
        c.setShapValue(-0.33);
        c.setRank(1);
        c.setContribution("SAFE");
        PredictionShapVO vo = new PredictionShapVO();
        vo.setCommitId(62L);
        vo.setPredictionId(700L);
        vo.setExplainerType("TreeExplainer");
        vo.setValueUnit("LOG_ODDS");
        vo.setSemanticTotalContribution(-0.71);
        vo.setContributions(List.of(c));
        vo.setTopN(1);
        when(predictionService.getShap(eq(62L), any())).thenReturn(vo);

        mockMvc.perform(get("/api/predictions/62/shap?topN=10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.explainerType").value("TreeExplainer"))
                .andExpect(jsonPath("$.data.semanticTotalContribution").value(-0.71))
                .andExpect(jsonPath("$.data.contributions[0].featureName").value("la"))
                .andExpect(jsonPath("$.data.contributions[0].rank").value(1));
    }

    @Test
    void shouldReturnBusinessErrorWhenCommitMissing() throws Exception {
        when(predictionService.predict(eq(404L), any()))
                .thenThrow(new BusinessException(404, "Commit 不存在：404"));

        mockMvc.perform(post("/api/predictions/404"))
                // GlobalExceptionHandler 将 HTTP 状态码对齐 body.code（404）
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value(404))
                .andExpect(jsonPath("$.message").value("Commit 不存在：404"))
                .andExpect(jsonPath("$.data").doesNotExist());
    }

    @Test
    void shouldReturnExplanationOnPost() throws Exception {
        PredictionVO vo = new PredictionVO();
        vo.setId(700L);
        vo.setCommitId(62L);
        vo.setModelCode("FINAL_FUSION_XGBOOST");
        vo.setPredictionLabel(0);
        vo.setRiskLevel("LOW");
        vo.setExplanationStatus("SUCCESS");
        vo.setLlmProvider("deepseek");
        vo.setLlmModel("deepseek-chat");
        vo.setChangeSummary("变更摘要");
        vo.setRiskReason("可能风险");
        vo.setDefectType(List.of("空指针风险"));
        vo.setRiskCode(List.of("UserService.java:88"));
        vo.setModifySuggestion(List.of("建议1"));
        vo.setTestSuggestion(List.of("测试1"));
        when(predictionService.generateExplanation(eq(62L), eq(10), eq(false))).thenReturn(vo);

        mockMvc.perform(post("/api/predictions/62/explanation").param("topN", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.explanationStatus").value("SUCCESS"))
                .andExpect(jsonPath("$.data.llmProvider").value("deepseek"))
                .andExpect(jsonPath("$.data.llmModel").value("deepseek-chat"))
                .andExpect(jsonPath("$.data.changeSummary").value("变更摘要"))
                .andExpect(jsonPath("$.data.defectType[0]").value("空指针风险"))
                .andExpect(jsonPath("$.data.riskCode[0]").value("UserService.java:88"))
                .andExpect(jsonPath("$.data.modifySuggestion[0]").value("建议1"))
                .andExpect(jsonPath("$.data.testSuggestion[0]").value("测试1"))
                // 预测结论随解释响应原样返回
                .andExpect(jsonPath("$.data.predictionLabel").value(0))
                .andExpect(jsonPath("$.data.riskLevel").value("LOW"));
    }

    @Test
    void shouldReturnFailedExplanationError() throws Exception {
        when(predictionService.generateExplanation(eq(62L), any(), anyBoolean()))
                .thenThrow(new BusinessException(500, "AI 解释生成失败：LLM 调用超时"));

        mockMvc.perform(post("/api/predictions/62/explanation"))
                // GlobalExceptionHandler 将 HTTP 状态码对齐 body.code（500）
                .andExpect(status().isInternalServerError())
                .andExpect(jsonPath("$.code").value(500))
                .andExpect(jsonPath("$.message").value("AI 解释生成失败：LLM 调用超时"))
                .andExpect(jsonPath("$.data").doesNotExist());
    }
}
