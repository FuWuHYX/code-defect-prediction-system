package com.codedefect.server.client;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import com.fasterxml.jackson.annotation.JsonAlias;
import com.fasterxml.jackson.annotation.JsonIgnore;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎（FastAPI）HTTP 客户端。
 *
 * 调用 GET {engine.base-url}/api/engine/health。
 * 任何连接拒绝、读写超时、非 2xx、响应体异常都会被吞掉并降级为 DOWN，
 * 绝不向上抛出异常导致调用方或应用启动崩溃。
 */
@Slf4j
@Component
public class EngineClient {

    /** 引擎健康检查相对路径 */
    private static final String HEALTH_PATH = "/api/engine/health";

    /** 降级返回中的服务名，与 FastAPI settings.SERVICE_CODE 保持一致 */
    private static final String SERVICE_NAME = "code-defect-engine";

    private static final String STATUS_UP = "UP";
    private static final String STATUS_DOWN = "DOWN";

    private final RestClient restClient;

    public EngineClient(@Qualifier("engineRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 查询引擎健康状态。
     *
     * @return 引擎健康信息；引擎不可用时返回 status=DOWN 的降级结果，不抛异常
     */
    public EngineHealth checkHealth() {
        try {
            EngineHealthResponse response = restClient.get()
                    .uri(HEALTH_PATH)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    // 非 2xx 默认抛 HttpStatusCodeException，统一在下面降级
                    .body(EngineHealthResponse.class);

            if (response == null || response.data() == null
                    || !Integer.valueOf(200).equals(response.code())) {
                log.warn("引擎健康检查返回异常响应：{}", response);
                return down();
            }
            return response.data();
        } catch (RestClientException e) {
            // 覆盖连接拒绝（ResourceAccessException）、超时、非 2xx（HttpStatusCodeException）等
            log.warn("调用 AI 引擎健康检查失败，降级为 DOWN：{}", e.getMessage());
            return down();
        } catch (Exception e) {
            // 兜底：反序列化等未预期异常也不允许影响主流程
            log.error("解析 AI 引擎健康检查响应失败，降级为 DOWN", e);
            return down();
        }
    }

    private EngineHealth down() {
        // 引擎不可达时 LLM 增强状态不可知，按未配置降级，避免前端误展示增强入口
        return new EngineHealth(SERVICE_NAME, STATUS_DOWN, false);
    }

    /**
     * 引擎健康数据，对应 FastAPI 返回 data 节点：
     * {"service": "code-defect-engine", "status": "UP", "llm_configured": true}
     * 入参兼容引擎 snake_case（llm_configured），对前端统一输出 camelCase。
     */
    public record EngineHealth(
            String service,
            String status,
            @JsonAlias("llm_configured") Boolean llmConfigured) {

        @JsonIgnore
        public boolean isUp() {
            return STATUS_UP.equals(status);
        }
    }

    /**
     * FastAPI 统一响应包装：
     * {"code": 200, "message": "success", "data": {...}}
     */
    private record EngineHealthResponse(Integer code, String message, EngineHealth data) {
    }
}
