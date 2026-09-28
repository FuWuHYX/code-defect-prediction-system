package com.codedefect.server.client;

import com.codedefect.server.dto.FeatureExtractDTO;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎（FastAPI）Commit 特征提取客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/features/extract。
 * 引擎失败统一以 code=500 + message 描述错误，本客户端转换为
 * {@link EngineFeatureException}，由上层 Service 处理（不写半成品数据）。
 */
@Slf4j
@Component
public class EngineFeatureClient {

    private static final String EXTRACT_PATH = "/api/engine/features/extract";

    private final RestClient restClient;

    public EngineFeatureClient(@Qualifier("engineLongRunningRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 提取单个 Commit 的代码特征 + 变更行为特征。
     *
     * @throws EngineFeatureException 引擎不可达、响应异常或提取失败
     */
    public EngineFeatureResult extract(FeatureExtractDTO request) {
        log.info("调用 Engine 特征提取：commitId={}, commitHash={}, version={}",
                request.commitId(), request.commitHash(), request.featureVersion());
        try {
            EngineFeatureResponse response = restClient.post()
                    .uri(EXTRACT_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(EngineFeatureResponse.class);

            if (response == null || response.data() == null) {
                throw new EngineFeatureException("引擎特征提取响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineFeatureException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "特征提取失败（引擎未返回错误原因）");
            }
            return response.data();
        } catch (EngineFeatureException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 特征提取失败：{}", e.getMessage());
            throw new EngineFeatureException("AI 引擎不可用或提取超时：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine 特征提取响应失败", e);
            throw new EngineFeatureException("解析引擎特征响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 引擎提取失败异常。
     */
    public static class EngineFeatureException extends RuntimeException {
        public EngineFeatureException(String message) {
            super(message);
        }

        public EngineFeatureException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /**
     * 代码特征：la / ld / lt / complexity / methodCount。
     */
    public record EngineCodeFeatures(
            @JsonProperty("la") Double la,
            @JsonProperty("ld") Double ld,
            @JsonProperty("lt") Double lt,
            @JsonProperty("complexity") Double complexity,
            @JsonProperty("methodCount") Integer methodCount
    ) {
    }

    /**
     * 变更行为特征：nf / nd / ns / entropy / nuc / age / ndev / exp / rexp / sexp。
     */
    public record EngineBehaviorFeatures(
            @JsonProperty("nf") Integer nf,
            @JsonProperty("nd") Integer nd,
            @JsonProperty("ns") Integer ns,
            @JsonProperty("entropy") Double entropy,
            @JsonProperty("nuc") Integer nuc,
            @JsonProperty("age") Double age,
            @JsonProperty("ndev") Integer ndev,
            @JsonProperty("exp") Double exp,
            @JsonProperty("rexp") Double rexp,
            @JsonProperty("sexp") Double sexp
    ) {
    }

    /**
     * 提取结果 data 节点。
     */
    public record EngineFeatureResult(
            @JsonProperty("commitId") Long commitId,
            @JsonProperty("commitHash") String commitHash,
            @JsonProperty("featureVersion") String featureVersion,
            @JsonProperty("codeFeatures") EngineCodeFeatures codeFeatures,
            @JsonProperty("changeBehaviorFeatures") EngineBehaviorFeatures behaviorFeatures
    ) {
    }

    /**
     * FastAPI 统一响应包装。
     */
    private record EngineFeatureResponse(
            Integer code,
            String message,
            EngineFeatureResult data
    ) {
    }
}
