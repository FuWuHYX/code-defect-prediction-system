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
 * Python AI 引擎（FastAPI）LLM 风险解释客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/explain/{commitId}?top_n=n。
 * LLM 只做解释与建议，不参与最终分类：返回中的预测标签/概率/风险等级
 * 仅用于核对，落库时绝不覆盖 prediction_result 的预测字段。
 *
 * 协议与预测接口一致：
 *   - HTTP 200 + body.code=200：解释成功；
 *   - HTTP 200 + body.code=500：失败，body.errorCode 为可枚举错误码
 *     （LLM_NOT_CONFIGURED / LLM_TIMEOUT / LLM_UNAVAILABLE /
 *      LLM_HTTP_ERROR / LLM_RESPONSE_INVALID / LLM_JSON_PARSE_ERROR /
 *      COMMIT_NOT_FOUND / FEATURE_NOT_FOUND / ...），message 为实际原因；
 *   - 网络层异常：FastAPI 不可用。
 */
@Slf4j
@Component
public class EngineExplanationClient {

    private static final String EXPLAIN_PATH = "/api/engine/explain/";

    private final RestClient restClient;

    public EngineExplanationClient(
            @Qualifier("engineSemanticRestClient") RestClient restClient) {
        // 链路含 Fusion 推理 + SHAP + LLM 生成（最长按 LLM_TIMEOUT 配置），
        // 复用长读超时客户端
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 生成 LLM 风险解释。
     *
     * @throws EngineExplanationException 引擎不可达、协议失败或解释业务失败
     */
    public EngineExplanationResult explain(Long commitId, Integer topN, boolean refresh) {
        int safeTopN = topN == null ? 10 : topN;
        // 引擎端查询参数为 snake_case：top_n（FastAPI Query 参数名）；
        // refresh=true 时引擎跳过 LLM 解释缓存强制重新生成
        String uri = EXPLAIN_PATH + commitId + "?top_n=" + safeTopN
                + "&refresh=" + refresh;
        log.info("调用 Engine LLM 解释：{}", uri);
        try {
            EngineExplanationResponse response = restClient.post()
                    .uri(uri)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(EngineExplanationResponse.class);

            if (response == null || response.data() == null) {
                String code = response == null ? null : response.errorCode();
                String msg = response != null && response.message() != null
                        && !response.message().isBlank()
                        ? response.message() : "引擎解释响应为空";
                throw new EngineExplanationException(msg, code);
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineExplanationException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "引擎解释失败（未返回错误原因）",
                        response.errorCode());
            }
            return response.data();
        } catch (EngineExplanationException e) {
            throw e;
        } catch (HttpClientErrorException e) {
            // 引擎 4xx（如 top_n 越界触发 FastAPI 422）为请求参数错误，不误报引擎不可用
            log.warn("Engine 拒绝解释请求 status={} body={}",
                    e.getStatusCode(), e.getResponseBodyAsString());
            throw new EngineExplanationException(
                    "引擎拒绝请求（参数错误）：" + e.getResponseBodyAsString(),
                    "ENGINE_BAD_REQUEST", e);
        } catch (RestClientException e) {
            log.warn("调用 Engine LLM 解释失败：{}", e.getMessage());
            throw new EngineExplanationException(
                    "AI 引擎不可用或解释超时：" + e.getMessage(),
                    "ENGINE_UNAVAILABLE", e);
        } catch (Exception e) {
            log.error("解析 Engine 解释响应失败", e);
            throw new EngineExplanationException(
                    "解析引擎解释响应失败：" + e.getMessage(),
                    "RESPONSE_PARSE_ERROR", e);
        }
    }

    /** 引擎解释失败异常：携带可枚举错误码与实际错误信息。 */
    public static class EngineExplanationException extends RuntimeException {
        private final String errorCode;

        public EngineExplanationException(String message, String errorCode) {
            super(message);
            this.errorCode = errorCode;
        }

        public EngineExplanationException(String message, String errorCode, Throwable cause) {
            super(message, cause);
            this.errorCode = errorCode;
        }

        public String getErrorCode() {
            return errorCode;
        }
    }

    /** LLM 解释成功 data 节点（六段产物 + 预测上下文 + 调用元信息）。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineExplanationResult(
            @JsonProperty("commitId") Long commitId,
            @JsonProperty("modelId") Long modelId,
            @JsonProperty("modelCode") String modelCode,
            @JsonProperty("modelVersion") String modelVersion,
            @JsonProperty("modelName") String modelName,
            @JsonProperty("predictionLabel") Integer predictionLabel,
            @JsonProperty("defectProbability") Double defectProbability,
            @JsonProperty("normalProbability") Double normalProbability,
            @JsonProperty("riskLevel") String riskLevel,
            @JsonProperty("changeSummary") String changeSummary,
            @JsonProperty("riskReason") String riskReason,
            @JsonProperty("defectType") List<String> defectType,
            @JsonProperty("riskCode") List<String> riskCode,
            @JsonProperty("modifySuggestion") List<String> modifySuggestion,
            @JsonProperty("testSuggestion") List<String> testSuggestion,
            @JsonProperty("llmProvider") String llmProvider,
            @JsonProperty("llmModel") String llmModel,
            @JsonProperty("inferenceTimeMs") Integer inferenceTimeMs,
            @JsonProperty("rawResponse") String rawResponse,
            @JsonProperty("shapAvailable") Boolean shapAvailable,
            @JsonProperty("diffSource") String diffSource,
            @JsonProperty("diffTruncated") Boolean diffTruncated,
            @JsonProperty("originalDiffChars") Integer originalDiffChars,
            @JsonProperty("includedFiles") Integer includedFiles,
            @JsonProperty("fileCount") Integer fileCount,
            @JsonProperty("topN") Integer topN,
            @JsonProperty("cached") Boolean cached,
            @JsonProperty("cachedAt") String cachedAt
    ) {
    }

    /** FastAPI 统一响应包装。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    private record EngineExplanationResponse(
            Integer code,
            String message,
            @JsonProperty("errorCode") String errorCode,
            EngineExplanationResult data
    ) {
    }
}
