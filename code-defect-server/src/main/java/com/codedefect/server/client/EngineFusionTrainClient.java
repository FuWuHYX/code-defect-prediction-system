package com.codedefect.server.client;

import java.util.List;
import java.util.Map;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎 Final Fusion Web 化训练客户端（内部接口）。
 *
 * 对应引擎路由（X-Engine-Token 由 RestClientConfig 统一注入）：
 *   POST /internal/fusion/train        同步预检通过后立即返回任务 id（后台线程训练）
 *   GET  /internal/fusion/tasks/{id}   查询训练任务进度 / 结果 / 错误
 *
 * 引擎业务失败约定为 HTTP 200 + body.code ∈ {400,404,409} + message，
 * 本客户端统一转换为 {@link EngineFusionException}，由 Service 转 BusinessException。
 * POST 本身不等待训练完成（训练在引擎后台线程执行，前端轮询进度）。
 */
@Slf4j
@Component
public class EngineFusionTrainClient {

    private static final String START_PATH = "/internal/fusion/train";
    private static final String TASK_PATH = "/internal/fusion/tasks/{taskId}";

    private final RestClient restClient;

    public EngineFusionTrainClient(
            @Qualifier("engineLongRunningRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 发起 Final Fusion 训练。引擎同步完成训练前校验（数据集 / 双类别 /
     * MySQL 标签分布 / 并发互斥）后立即返回任务 id。
     *
     * @throws EngineFusionException 预检失败（code=400/409）、引擎不可达或响应异常
     */
    public String startTrain() {
        log.info("调用 Engine 启动 Final Fusion 后台训练：{}", START_PATH);
        try {
            StartResponse response = restClient.post()
                    .uri(START_PATH)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(StartResponse.class);

            if (response == null) {
                throw new EngineFusionException("引擎训练响应为空");
            }
            // 必须先判定业务 code：预检失败时引擎返回 code=400/409 + message 且 data=null，
            // 若先判 data 会吞掉真实失败原因（历史缺陷：界面只见“引擎训练响应为空”）。
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineFusionException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "Final Fusion 训练启动失败（引擎未返回原因）");
            }
            if (response.data() == null) {
                throw new EngineFusionException("引擎训练响应为空");
            }
            String taskId = response.data().taskId();
            if (taskId == null || taskId.isBlank()) {
                throw new EngineFusionException("引擎未返回训练任务 id");
            }
            return taskId;
        } catch (EngineFusionException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 启动 Final Fusion 训练失败：{}", e.getMessage());
            throw new EngineFusionException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine Final Fusion 启动响应失败", e);
            throw new EngineFusionException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 查询训练任务。
     *
     * @throws EngineFusionException 任务不存在（code=404）、引擎不可达或响应异常
     */
    public EngineFusionTask getTask(String taskId) {
        try {
            TaskResponse response = restClient.get()
                    .uri(TASK_PATH, taskId)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(TaskResponse.class);

            if (response == null) {
                throw new EngineFusionException("引擎任务响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineFusionException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "训练任务查询失败（引擎未返回原因）");
            }
            if (response.data() == null) {
                throw new EngineFusionException("训练任务不存在：" + taskId);
            }
            return response.data();
        } catch (EngineFusionException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("查询 Engine Final Fusion 任务失败：{}", e.getMessage());
            throw new EngineFusionException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine Final Fusion 任务响应失败", e);
            throw new EngineFusionException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /** 引擎调用失败异常。 */
    public static class EngineFusionException extends RuntimeException {
        public EngineFusionException(String message) {
            super(message);
        }

        public EngineFusionException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /** 启动接口 data 节点。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record StartData(@JsonProperty("taskId") String taskId,
                            @JsonProperty("status") String status) {
    }

    private record StartResponse(Integer code, String message, StartData data) {
    }

    private record TaskResponse(Integer code, String message, EngineFusionTask data) {
    }

    /**
     * 引擎后台任务快照（字段与引擎 BackgroundTaskStore 落盘 JSON 对齐，snake_case）。
     * stats / result 结构由引擎定义，原样透传给前端。
     */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineFusionTask(
            @JsonProperty("task_id") String taskId,
            @JsonProperty("kind") String kind,
            @JsonProperty("status") String status,
            @JsonProperty("stage") String stage,
            @JsonProperty("percent") Integer percent,
            @JsonProperty("message") String message,
            @JsonProperty("steps") List<Step> steps,
            @JsonProperty("stats") Map<String, Object> stats,
            @JsonProperty("result") Map<String, Object> result,
            @JsonProperty("error") String error,
            @JsonProperty("started_at") String startedAt,
            @JsonProperty("updated_at") String updatedAt,
            @JsonProperty("finished_at") String finishedAt) {
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public record Step(
            @JsonProperty("key") String key,
            @JsonProperty("label") String label,
            @JsonProperty("status") String status) {
    }
}
