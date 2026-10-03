package com.codedefect.server.client;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.util.List;

/**
 * Python AI 引擎（FastAPI）Final Fusion 在线预测客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/predict/{commitId}?top_n=n。
 * 引擎对成功 / 失败使用协议化分离：
 *   - HTTP 200 + body.code=200：预测成功（SHAP 可能单独 FAILED，不影响预测）；
 *   - HTTP 200 + body.code=500：预测失败，body.errorCode 为可枚举错误码
 *     （COMMIT_NOT_FOUND / FEATURE_NOT_FOUND / EMBEDDING_ERROR /
 *      MODEL_NOT_FOUND / MODEL_LOAD_ERROR / DIMENSION_MISMATCH /
 *      NON_FINITE_FEATURE / INVALID_PROBABILITY / ...），message 为实际原因；
 *   - 网络层异常：FastAPI 不可用。
 * 本客户端只做协议转换，不做任何降级伪装：失败一律抛
 * {@link EnginePredictionException}（携带 errorCode 与实际错误信息）。
 */
@Slf4j
@Component
public class EnginePredictionClient {

    private static final String PREDICT_PATH = "/api/engine/predict/";

    private final RestClient restClient;

    public EnginePredictionClient(
            @Qualifier("engineSemanticRestClient") RestClient restClient) {
        // embedding 冷启动（CPU 编码）可能较慢，复用 20min 读超时客户端
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 执行 Final Fusion 在线预测（含 SHAP）。
     *
     * @throws EnginePredictionException 引擎不可达、协议失败或预测业务失败
     */
    public EnginePredictionResult predict(Long commitId, Integer topN) {
        int safeTopN = topN == null ? 10 : topN;
        // 引擎端查询参数为 snake_case：top_n（FastAPI Query 参数名）
        String uri = PREDICT_PATH + commitId + "?top_n=" + safeTopN;
        log.info("调用 Engine 在线预测：{}", uri);
        try {
            EnginePredictionResponse response = restClient.post()
                    .uri(uri)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(EnginePredictionResponse.class);

            if (response == null || response.data() == null) {
                String code = response == null ? null : response.errorCode();
                String msg = response != null && response.message() != null
                        && !response.message().isBlank()
                        ? response.message() : "引擎预测响应为空";
                throw new EnginePredictionException(msg, code);
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EnginePredictionException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "引擎预测失败（未返回错误原因）",
                        response.errorCode());
            }
            return response.data();
        } catch (EnginePredictionException e) {
            throw e;
        } catch (HttpClientErrorException e) {
            // 引擎 4xx（如 FastAPI 对 top_n 越界返回 422）属于请求参数错误，
            // 不能误报为引擎不可用，交由上层映射为 400
            log.warn("Engine 拒绝预测请求 status={} body={}",
                    e.getStatusCode(), e.getResponseBodyAsString());
            throw new EnginePredictionException(
                    "引擎拒绝请求（参数错误）：" + e.getResponseBodyAsString(),
                    "ENGINE_BAD_REQUEST", e);
        } catch (RestClientException e) {
            log.warn("调用 Engine 在线预测失败：{}", e.getMessage());
            throw new EnginePredictionException(
                    "AI 引擎不可用或预测超时：" + e.getMessage(), "ENGINE_UNAVAILABLE", e);
        } catch (Exception e) {
            log.error("解析 Engine 预测响应失败", e);
            throw new EnginePredictionException(
                    "解析引擎预测响应失败：" + e.getMessage(), "RESPONSE_PARSE_ERROR", e);
        }
    }

    /** 引擎预测失败异常：携带可枚举错误码与实际错误信息。 */
    public static class EnginePredictionException extends RuntimeException {
        private final String errorCode;

        public EnginePredictionException(String message, String errorCode) {
            super(message);
            this.errorCode = errorCode;
        }

        public EnginePredictionException(String message, String errorCode, Throwable cause) {
            super(message, cause);
            this.errorCode = errorCode;
        }

        public String getErrorCode() {
            return errorCode;
        }
    }

    /** 单特征 SHAP 贡献。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineContribution(
            @JsonProperty("featureName") String featureName,
            @JsonProperty("featureDisplayName") String featureDisplayName,
            @JsonProperty("featureValue") Double featureValue,
            @JsonProperty("shapValue") Double shapValue,
            @JsonProperty("absShapValue") Double absShapValue,
            @JsonProperty("rank") Integer rank,
            @JsonProperty("contribution") String contribution
    ) {
    }

    /** SHAP 解释块（status=FAILED 时仅 errorCode/errorMessage 有意义）。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineShap(
            @JsonProperty("status") String status,
            @JsonProperty("explainerType") String explainerType,
            @JsonProperty("valueUnit") String valueUnit,
            @JsonProperty("baseValue") Double baseValue,
            @JsonProperty("predictionValue") Double predictionValue,
            @JsonProperty("defectProbability") Double defectProbability,
            @JsonProperty("topN") Integer topN,
            @JsonProperty("jitContributions") List<EngineContribution> jitContributions,
            @JsonProperty("semanticTotalContribution") Double semanticTotalContribution,
            @JsonProperty("semanticAbsContribution") Double semanticAbsContribution,
            @JsonProperty("semanticFeature") EngineContribution semanticFeature,
            @JsonProperty("errorCode") String errorCode,
            @JsonProperty("errorMessage") String errorMessage
    ) {
    }

    /** 预测成功 data 节点。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EnginePredictionResult(
            @JsonProperty("commitId") Long commitId,
            @JsonProperty("modelId") Long modelId,
            @JsonProperty("modelCode") String modelCode,
            @JsonProperty("modelVersion") String modelVersion,
            @JsonProperty("modelName") String modelName,
            @JsonProperty("predictionLabel") Integer predictionLabel,
            @JsonProperty("defectProbability") Double defectProbability,
            @JsonProperty("normalProbability") Double normalProbability,
            @JsonProperty("riskLevel") String riskLevel,
            @JsonProperty("thresholdValue") Double thresholdValue,
            @JsonProperty("inferenceTimeMs") Integer inferenceTimeMs,
            @JsonProperty("jitDim") Integer jitDim,
            @JsonProperty("embeddingDim") Integer embeddingDim,
            @JsonProperty("fusionDim") Integer fusionDim,
            @JsonProperty("diffSource") String diffSource,
            @JsonProperty("embeddingCacheHit") Boolean embeddingCacheHit,
            @JsonProperty("sanitizedJitCells") Integer sanitizedJitCells,
            @JsonProperty("shap") EngineShap shap
    ) {
    }

    /** FastAPI 统一响应包装。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    private record EnginePredictionResponse(
            Integer code,
            String message,
            @JsonProperty("errorCode") String errorCode,
            EnginePredictionResult data
    ) {
    }
}
