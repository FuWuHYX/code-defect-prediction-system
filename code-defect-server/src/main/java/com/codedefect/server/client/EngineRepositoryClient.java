package com.codedefect.server.client;

import com.codedefect.server.dto.RepositorySyncDTO;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎（FastAPI）Git 仓库同步客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/repository/sync。
 * Engine 对同步失败不返回 5xx，而是统一包装为
 * {"code":500,"message":"repository sync failed","data":{"status":"FAILED","error":"..."}}，
 * 本客户端负责把业务失败与网络异常统一转换为 {@link EngineSyncException}，
 * 由上层 Service 落库 FAILED 状态，异常不在此吞掉。
 */
@Slf4j
@Component
public class EngineRepositoryClient {

    private static final String SYNC_PATH = "/api/engine/repository/sync";

    private final RestClient restClient;

    public EngineRepositoryClient(@Qualifier("engineLongRunningRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 执行 Clone / Pull。
     *
     * @return 成功时的同步结果数据
     * @throws EngineSyncException 引擎不可达、返回异常结构或同步失败
     */
    public EngineSyncResult sync(RepositorySyncDTO request) {
        log.info("调用 Engine 仓库同步：projectId={}, branch={}, localPath={}",
                request.projectId(), request.branch(), request.localPath());
        try {
            EngineSyncResponse response = restClient.post()
                    .uri(SYNC_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(EngineSyncResponse.class);

            if (response == null || response.data() == null) {
                throw new EngineSyncException("引擎同步响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())
                    || !"SUCCESS".equals(response.data().status())) {
                String error = response.data().error();
                if (error == null || error.isBlank()) {
                    error = response.message();
                }
                throw new EngineSyncException(error != null && !error.isBlank()
                        ? error : "仓库同步失败（引擎未返回错误原因）");
            }
            return response.data();
        } catch (EngineSyncException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 仓库同步失败：{}", e.getMessage());
            throw new EngineSyncException("AI 引擎不可达或同步超时：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine 仓库同步响应失败", e);
            throw new EngineSyncException("解析引擎同步响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 引擎同步失败异常。
     */
    public static class EngineSyncException extends RuntimeException {
        public EngineSyncException(String message) {
            super(message);
        }

        public EngineSyncException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /**
     * 成功结果 data 节点：
     * {"status":"SUCCESS","localPath":"./repositories/x","branch":"main",
     *  "headHash":"...","operation":"CLONE"}
     */
    public record EngineSyncResult(
            String status,
            String localPath,
            String branch,
            String headHash,
            String operation,
            String error
    ) {
    }

    /**
     * FastAPI 统一响应包装。
     */
    private record EngineSyncResponse(
            Integer code,
            String message,
            EngineSyncResult data
    ) {
    }
}
