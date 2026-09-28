package com.codedefect.server.client;

import com.codedefect.server.client.EngineModelClient.EngineTrainResult;
import com.codedefect.server.dto.SemanticTrainDTO;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎（FastAPI）CodeBERT 语义模型客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/semantic/train。
 * 响应结构与 XGBoost /models/train 对齐（额外语义字段忽略未知属性即可），
 * 因此直接复用 {@link EngineTrainResult}。
 * CPU 批量编码可能较慢，使用 20 分钟读取超时的 engineSemanticRestClient。
 */
@Slf4j
@Component
public class EngineSemanticClient {

    private static final String SEMANTIC_TRAIN_PATH = "/api/engine/semantic/train";

    private final RestClient restClient;

    public EngineSemanticClient(@Qualifier("engineSemanticRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 训练 CodeBERT Semantic Baseline。
     *
     * @throws EngineSemanticException 模型加载失败、语义提取失败、引擎不可达或超时
     */
    public EngineTrainResult train(SemanticTrainDTO request) {
        log.info("调用 Engine 语义模型训练：modelCode={}, modelVersion={}, localPath={}, samples={}",
                request.modelCode(), request.modelVersion(), request.localPath(),
                request.samples() == null ? 0 : request.samples().size());
        try {
            SemanticTrainResponse response = restClient.post()
                    .uri(SEMANTIC_TRAIN_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(SemanticTrainResponse.class);

            if (response == null || response.data() == null) {
                throw new EngineSemanticException("引擎语义训练响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineSemanticException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "语义模型训练失败（引擎未返回错误原因）");
            }
            return response.data();
        } catch (EngineSemanticException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 语义模型训练失败：{}", e.getMessage());
            throw new EngineSemanticException("AI 引擎不可用或语义训练超时：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine 语义训练响应失败", e);
            throw new EngineSemanticException("解析引擎语义训练响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 引擎语义训练失败异常。
     */
    public static class EngineSemanticException extends RuntimeException {
        public EngineSemanticException(String message) {
            super(message);
        }

        public EngineSemanticException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /**
     * FastAPI 统一响应包装（data 结构与 XGBoost 训练结果对齐，额外字段自动忽略）。
     */
    private record SemanticTrainResponse(
            Integer code,
            String message,
            EngineTrainResult data
    ) {
    }
}
