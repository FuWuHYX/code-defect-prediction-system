package com.codedefect.server.client;

import com.codedefect.server.dto.ModelTrainDTO;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎（FastAPI）模型训练客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/models/train。
 * 引擎失败统一以 code=500 + message 描述错误（含数据校验失败原因），
 * 本客户端转换为 {@link EngineModelException}，由上层 Service 处理。
 */
@Slf4j
@Component
public class EngineModelClient {

    private static final String TRAIN_PATH = "/api/engine/models/train";
    private static final String EXPORT_PATH = "/api/engine/results/export";

    private final RestClient restClient;

    public EngineModelClient(@Qualifier("engineLongRunningRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 训练 XGBoost Baseline 模型。
     *
     * @throws EngineModelException 数据校验失败、引擎不可达或训练异常
     */
    public EngineTrainResult train(ModelTrainDTO request) {
        log.info("调用 Engine 模型训练：modelCode={}, modelVersion={}, featureVersion={}, samples={}",
                request.modelCode(), request.modelVersion(), request.featureVersion(),
                request.samples() == null ? 0 : request.samples().size());
        try {
            EngineTrainResponse response = restClient.post()
                    .uri(TRAIN_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(EngineTrainResponse.class);

            if (response == null) {
                throw new EngineModelException("引擎训练响应为空");
            }
            // 先判定业务 code，避免引擎以 code=400/409 + message + data=null 返回
            // 预检失败原因时被“响应为空”吞掉真实提示。
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineModelException(
                        response.message() != null && !response.message().isBlank()
                            ? response.message()
                            : "模型训练失败（引擎未返回错误原因）");
            }
            if (response.data() == null) {
                throw new EngineModelException("引擎训练响应为空");
            }
            return response.data();
        } catch (EngineModelException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 模型训练失败：{}", e.getMessage());
            throw new EngineModelException("AI 引擎不可用或训练超时：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine 模型训练响应失败", e);
            throw new EngineModelException("解析引擎训练响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 请求 Engine 将本次实验结果导出为本地 JSON/CSV 文件。
     * 由调用方 best-effort 使用：失败抛 {@link EngineModelException}，不影响训练主流程。
     *
     * @param payload 结构见 Engine app/schemas/results_schema.py
     * @throws EngineModelException 引擎不可达、导出失败或响应异常
     */
    public void exportResult(Object payload) {
        log.info("调用 Engine 实验结果导出：{}", EXPORT_PATH);
        try {
            EngineApiResponse response = restClient.post()
                    .uri(EXPORT_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .retrieve()
                    .body(EngineApiResponse.class);

            if (response == null) {
                throw new EngineModelException("引擎导出响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineModelException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "实验结果导出失败（引擎未返回错误原因）");
            }
        } catch (EngineModelException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 实验结果导出失败：{}", e.getMessage());
            throw new EngineModelException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine 实验结果导出响应失败", e);
            throw new EngineModelException("解析引擎导出响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 引擎训练失败异常。
     */
    public static class EngineModelException extends RuntimeException {
        public EngineModelException(String message) {
            super(message);
        }

        public EngineModelException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /**
     * 测试集评估指标；无法计算的项为 null。
     */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineTrainMetrics(
            @JsonProperty("accuracy") Double accuracy,
            @JsonProperty("precision") Double precision,
            @JsonProperty("recall") Double recall,
            @JsonProperty("f1") Double f1,
            @JsonProperty("rocAuc") Double rocAuc,
            @JsonProperty("prAuc") Double prAuc,
            @JsonProperty("confusionMatrix") Integer[][] confusionMatrix,
            @JsonProperty("metricNote") String metricNote
    ) {
    }

    /**
     * 训练结果 data 节点。
     */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineTrainResult(
            @JsonProperty("modelCode") String modelCode,
            @JsonProperty("featureVersion") String featureVersion,
            @JsonProperty("modelVersion") String modelVersion,
            @JsonProperty("framework") String framework,
            @JsonProperty("featureGroup") String featureGroup,
            @JsonProperty("splitMethod") String splitMethod,
            @JsonProperty("totalSamples") Integer totalSamples,
            @JsonProperty("trainSamples") Integer trainSamples,
            @JsonProperty("testSamples") Integer testSamples,
            @JsonProperty("positiveSamples") Integer positiveSamples,
            @JsonProperty("negativeSamples") Integer negativeSamples,
            @JsonProperty("metrics") EngineTrainMetrics metrics,
            @JsonProperty("modelFilePath") String modelFilePath,
            @JsonProperty("featureNames") java.util.List<String> featureNames,
            @JsonProperty("trainTimeMs") Integer trainTimeMs
    ) {
    }

    /**
     * FastAPI 统一响应包装。
     */
    private record EngineTrainResponse(
            Integer code,
            String message,
            EngineTrainResult data
    ) {
    }

    /**
     * FastAPI 统一响应包装（导出结果 data 节点无需解析）。
     */
    private record EngineApiResponse(
            Integer code,
            String message,
            Object data
    ) {
    }
}
