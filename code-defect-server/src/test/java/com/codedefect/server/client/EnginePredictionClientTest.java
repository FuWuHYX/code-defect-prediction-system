package com.codedefect.server.client;

import com.codedefect.server.client.EnginePredictionClient.EnginePredictionException;
import com.codedefect.server.client.EnginePredictionClient.EnginePredictionResult;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withServerError;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

/**
 * {@link EnginePredictionClient} 协议测试：
 * 成功解析、业务失败（code=500+errorCode）、FastAPI 5xx。
 */
class EnginePredictionClientTest {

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
                "thresholdValue": 0.5,
                "inferenceTimeMs": 41,
                "jitDim": 15,
                "embeddingDim": 768,
                "fusionDim": 783,
                "diffSource": "git",
                "embeddingCacheHit": true,
                "sanitizedJitCells": 0,
                "shap": {
                  "status": "SUCCESS",
                  "explainerType": "TreeExplainer",
                  "valueUnit": "LOG_ODDS",
                  "baseValue": -0.21,
                  "predictionValue": -1.14,
                  "defectProbability": 0.2419,
                  "topN": 2,
                  "jitContributions": [
                    {"featureName":"la","featureDisplayName":"新增代码行数",
                     "featureValue":12.0,"shapValue":-0.33,"absShapValue":0.33,
                     "rank":1,"contribution":"SAFE"},
                    {"featureName":"nf","featureDisplayName":"修改文件数",
                     "featureValue":2.0,"shapValue":0.11,"absShapValue":0.11,
                     "rank":2,"contribution":"RISK"}
                  ],
                  "semanticTotalContribution": -0.71,
                  "semanticAbsContribution": 0.71,
                  "semanticFeature": {"featureName":"CODEBERT_SEMANTIC_TOTAL",
                     "featureDisplayName":"CodeBERT 语义贡献（768维聚合）",
                     "featureValue":null,"shapValue":-0.71,"absShapValue":0.71,
                     "rank":null,"contribution":"SAFE"},
                  "errorCode": null,
                  "errorMessage": null
                }
              }
            }
            """;

    @Test
    void shouldParseSuccessPayload() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EnginePredictionClient client = new EnginePredictionClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/predict/62?top_n=10"))
                .andExpect(method(HttpMethod.POST))
                .andRespond(withSuccess(SUCCESS_JSON, MediaType.APPLICATION_JSON));

        EnginePredictionResult r = client.predict(62L, 10);

        assertEquals(62L, r.commitId());
        assertEquals(36L, r.modelId());
        assertEquals("FINAL_FUSION_XGBOOST", r.modelCode());
        assertEquals(0, r.predictionLabel());
        assertEquals(0.2419, r.defectProbability(), 1e-9);
        assertEquals("LOW", r.riskLevel());
        assertEquals(783, r.fusionDim());
        assertTrue(r.embeddingCacheHit());
        assertNotNull(r.shap());
        assertEquals("SUCCESS", r.shap().status());
        assertEquals("TreeExplainer", r.shap().explainerType());
        assertEquals(2, r.shap().jitContributions().size());
        assertEquals("la", r.shap().jitContributions().get(0).featureName());
        assertEquals(-0.71, r.shap().semanticTotalContribution(), 1e-9);
        assertEquals("CODEBERT_SEMANTIC_TOTAL",
                r.shap().semanticFeature().featureName());
        server.verify();
    }

    @Test
    void shouldThrowWithErrorCodeWhenEngineBusinessFailure() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EnginePredictionClient client = new EnginePredictionClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/predict/99?top_n=10"))
                .andRespond(withSuccess("""
                        {"code":500,"message":"commit_id=99 无法获取 Commit 数据：不存在",
                         "errorCode":"COMMIT_NOT_FOUND","data":null}
                        """, MediaType.APPLICATION_JSON));

        EnginePredictionException ex = assertThrows(
                EnginePredictionException.class, () -> client.predict(99L, 10));
        assertEquals("COMMIT_NOT_FOUND", ex.getErrorCode());
        assertTrue(ex.getMessage().contains("不存在"));
        server.verify();
    }

    @Test
    void shouldThrowWhenFastApiReturns5xx() {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        EnginePredictionClient client = new EnginePredictionClient(
                builder.baseUrl(STUB_BASE_URL).build());

        server.expect(requestTo(STUB_BASE_URL + "/api/engine/predict/62?top_n=10"))
                .andRespond(withServerError());

        EnginePredictionException ex = assertThrows(
                EnginePredictionException.class, () -> client.predict(62L, 10));
        assertEquals("ENGINE_UNAVAILABLE", ex.getErrorCode());
        server.verify();
    }
}
