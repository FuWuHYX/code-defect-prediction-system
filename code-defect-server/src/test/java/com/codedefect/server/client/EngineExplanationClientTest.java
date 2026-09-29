package com.codedefect.server.client;

import com.codedefect.server.client.EngineExplanationClient.EngineExplanationException;
import com.codedefect.server.client.EngineExplanationClient.EngineExplanationResult;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withServerError;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

/**
 * {@link EngineExplanationClient} 协议测试：
 * 成功解析六段解释、业务失败（code=500+errorCode，如 LLM_TIMEOUT）、FastAPI 5xx。
 */
class EngineExplanationClientTest {

    private static final String STUB_BASE_URL = "http://engine-stub";

    private static final String SUCCESS_JSON = """
            {
              "code": 200,
              "message": "success",
              "errorCode": null,
              "data": {
                "commitId": 62,
                "modelId": 36,
                "modelCode": "FINAL_FUSION_XGBOOST",
                "modelVersion": "v1",
                "modelName": "Final Fusion-XGBoost",
                "predictionLabel": 0,
                "defectProbability": 0.2419,
                "normalProbability": 0.7581,
                "riskLevel": "LOW",
                "changeSummary": "本次变更新增用户判空分支",
                "riskReason": "该变更可能存在空指针风险",
                "defectType": ["空指针风险", "边界条件风险"],
                "riskCode": ["UserService.java:88 if (user != null)"],
                "modifySuggestion": ["建议补充空集合处理", "建议抽取独立方法"],
                "testSuggestion": ["建议补充 user=null 单元测试", "建议补充边界值测试"],
                "llmProvider": "deepseek",
                "llmModel": "deepseek-chat",
                "inferenceTimeMs": 1820,
                "rawResponse": "{\\\"changeSummary\\\":\\\"本次变更新增用户判空分支\\\"}",
                "shapAvailable": true,
                "diffSource": "git",
                "diffTruncated": false,
                "originalDiffChars": 512,
                "includedFiles": 1,
                "fileCount": 1,
                "topN": 10
              }
            }
            """;

    @Test
    void shouldParseSuccessPayload() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineExplanationClient client = new EngineExplanationClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/explain/62?top_n=10&refresh=false"))
                .andExpect(method(HttpMethod.POST))
                .andRespond(withSuccess(SUCCESS_JSON, MediaType.APPLICATION_JSON));

        EngineExplanationResult r = client.explain(62L, 10, false);

        assertEquals(62L, r.commitId());
        assertEquals(36L, r.modelId());
        assertEquals("FINAL_FUSION_XGBOOST", r.modelCode());
        // 预测结论仅随接口回传用于核对
        assertEquals(0, r.predictionLabel());
        assertEquals(0.2419, r.defectProbability(), 1e-9);
        assertEquals("LOW", r.riskLevel());
        // 六段 LLM 产物
        assertEquals("本次变更新增用户判空分支", r.changeSummary());
        assertEquals("该变更可能存在空指针风险", r.riskReason());
        assertEquals(2, r.defectType().size());
        assertEquals("空指针风险", r.defectType().get(0));
        assertEquals(1, r.riskCode().size());
        assertTrue(r.riskCode().get(0).contains("UserService.java:88"));
        assertEquals(2, r.modifySuggestion().size());
        assertEquals(2, r.testSuggestion().size());
        assertEquals("deepseek", r.llmProvider());
        assertEquals("deepseek-chat", r.llmModel());
        assertEquals(1820, r.inferenceTimeMs());
        assertFalse(r.diffTruncated());
        server.verify();
    }

    @Test
    void shouldThrowWithErrorCodeWhenLlmTimesOut() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineExplanationClient client = new EngineExplanationClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/explain/62?top_n=10&refresh=false"))
                .andRespond(withSuccess("""
                        {"code":500,"message":"LLM 调用超时（60000ms）",
                         "errorCode":"LLM_TIMEOUT","data":null}
                        """, MediaType.APPLICATION_JSON));

        EngineExplanationException ex = assertThrows(
                EngineExplanationException.class, () -> client.explain(62L, 10, false));
        assertEquals("LLM_TIMEOUT", ex.getErrorCode());
        assertTrue(ex.getMessage().contains("超时"));
        server.verify();
    }

    @Test
    void shouldThrowWhenFastApiReturns5xx() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineExplanationClient client = new EngineExplanationClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/explain/62?top_n=10&refresh=false"))
                .andRespond(withServerError());

        EngineExplanationException ex = assertThrows(
                EngineExplanationException.class, () -> client.explain(62L, 10, false));
        assertEquals("ENGINE_UNAVAILABLE", ex.getErrorCode());
        server.verify();
    }

    @Test
    void shouldDefaultTopNTo10WhenNull() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EngineExplanationClient client = new EngineExplanationClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/explain/62?top_n=10&refresh=false"))
                .andExpect(method(HttpMethod.POST))
                .andRespond(withSuccess(SUCCESS_JSON, MediaType.APPLICATION_JSON));

        client.explain(62L, null, false);
        server.verify();
    }
}
