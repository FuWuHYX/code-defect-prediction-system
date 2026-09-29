package com.codedefect.server.client;

import java.util.List;
import java.util.Map;

import com.codedefect.server.dto.SzzApplyRequestDTO;
import com.codedefect.server.dto.SzzRunRequestDTO;
import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClientException;

/**
 * Python AI 引擎 SZZ 缺陷标注内部接口客户端。
 *
 * 对应引擎路由（X-Engine-Token 由 RestClientConfig 统一注入）：
 *   POST /internal/szz/tasks        启动项目级 SZZ 分析，返回任务 id
 *   GET  /internal/szz/tasks/{id}   查询任务进度
 *   GET  /internal/szz/candidates   读取候选 / blame 证据 / 审核状态
 *   POST /internal/szz/apply        保存审核决策（review 试算 / apply 写回标签）
 *   GET  /internal/labels/stats     标签计数与来源分布
 *
 * SZZ git blame 可能耗时数分钟，统一走 5 分钟长超时 RestClient。
 * 引擎业务失败约定 HTTP 200 + body.code ∈ {400,404,409} + message，
 * 本客户端统一转换为 {@link EngineSzzException}，由 Service 转 BusinessException。
 */
@Slf4j
@Component
public class EngineSzzClient {

    private static final String START_TASK_PATH = "/internal/szz/tasks";
    private static final String ACTIVE_TASK_PATH = "/internal/szz/tasks/active";
    private static final String TASK_PATH = "/internal/szz/tasks/{taskId}";
    private static final String CANDIDATES_PATH = "/internal/szz/candidates";
    private static final String APPLY_PATH = "/internal/szz/apply";
    private static final String LABEL_STATS_PATH = "/internal/labels/stats";
    private static final String RUNS_PATH = "/internal/szz/runs";

    private final org.springframework.web.client.RestClient restClient;

    public EngineSzzClient(
            @Qualifier("engineLongRunningRestClient") org.springframework.web.client.RestClient restClient) {
        this.restClient = restClient;
    }

    /** 启动项目级 SZZ 分析，返回引擎任务 id。 */
    public String startTask(SzzRunRequestDTO request) {
        log.info("调用 Engine 启动 SZZ 分析 projectId={}", request.projectId());
        try {
            StartResponse response = restClient.post()
                    .uri(START_TASK_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(StartResponse.class);
            if (response == null) {
                throw new EngineSzzException("引擎 SZZ 响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                // 409：同项目已有任务进行中，携带 taskId 供前端接续轮询
                String conflictTaskId = response.data() == null
                        ? null : response.data().taskId();
                throw businessFailure(response.code(),
                        engineMessage(response.message(), "SZZ 分析启动失败"),
                        conflictTaskId);
            }
            if (response.data() == null) {
                throw new EngineSzzException("引擎 SZZ 响应为空");
            }
            String taskId = response.data().taskId();
            if (taskId == null || taskId.isBlank()) {
                throw new EngineSzzException("引擎未返回 SZZ 任务 id");
            }
            return taskId;
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine 启动 SZZ 失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine SZZ 启动响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /** 查询项目当前活动任务；无活动任务时返回 null。 */
    public EngineSzzTask getActiveTask(Long projectId) {
        try {
            TaskResponse response = restClient.get()
                    .uri(ACTIVE_TASK_PATH + "?projectId={projectId}", projectId)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(TaskResponse.class);
            if (response == null || !Integer.valueOf(200).equals(response.code())) {
                throw businessFailure(response == null ? null : response.code(),
                        engineMessage(response == null ? null : response.message(),
                                "SZZ 活动任务查询失败"), null);
            }
            return response.data();
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("查询 Engine SZZ 活动任务失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine SZZ 活动任务响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /** 查询项目最近运行历史（参数 / 候选数 / 耗时）。 */
    public Map<String, Object> getRuns(Long projectId, int limit) {
        try {
            DataResponse response = restClient.get()
                    .uri(RUNS_PATH + "?projectId={projectId}&limit={limit}",
                            projectId, limit)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(DataResponse.class);
            return unwrap(response, "SZZ 运行历史查询失败");
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("查询 Engine SZZ 运行历史失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine SZZ 运行历史响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /** 查询 SZZ 任务进度。 */
    public EngineSzzTask getTask(String taskId) {
        try {
            TaskResponse response = restClient.get()
                    .uri(TASK_PATH, taskId)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(TaskResponse.class);
            if (response == null) {
                throw new EngineSzzException("引擎任务响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw businessFailure(response.code(),
                        engineMessage(response.message(), "SZZ 任务查询失败"));
            }
            if (response.data() == null) {
                throw new EngineSzzException("SZZ 任务不存在：" + taskId);
            }
            return response.data();
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("查询 Engine SZZ 任务失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine SZZ 任务响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 读取候选 / 证据 / 审核状态（引擎定义结构，原样透传）。
     *
     * @param page          页码，从 1 开始
     * @param pageSize      每页条数，0 表示不分页
     * @param evidenceLimit 单候选证据条数（引擎侧上限 200）
     */
    public Map<String, Object> getCandidates(Long projectId, String confidence,
                                             String decision, String keyword,
                                             int page, int pageSize,
                                             int evidenceLimit) {
        try {
            String uri = CANDIDATES_PATH + "?projectId={projectId}"
                    + "&confidence={confidence}&decision={decision}&keyword={keyword}"
                    + "&page={page}&pageSize={pageSize}&evidenceLimit={evidenceLimit}";
            DataResponse response = restClient.get()
                    .uri(uri, projectId,
                            confidence == null ? "ALL" : confidence,
                            decision == null ? "ALL" : decision,
                            keyword == null ? "" : keyword,
                            page, pageSize, evidenceLimit)
                    .accept(MediaType.APPLICATION_JSON)
                    .retrieve()
                    .body(DataResponse.class);
            return unwrap(response, "SZZ 候选查询失败");
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("查询 Engine SZZ 候选失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine SZZ 候选响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /** 保存审核决策（review 试算 / apply 写回）。 */
    public Map<String, Object> apply(SzzApplyRequestDTO request) {
        try {
            DataResponse response = restClient.post()
                    .uri(APPLY_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(DataResponse.class);
            return unwrap(response, "SZZ 审核写回失败");
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("Engine SZZ apply 失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine SZZ apply 响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    /** 标签计数与来源分布（projectId 为 null 时全局）。 */
    public Map<String, Object> getLabelStats(Long projectId) {
        try {
            DataResponse response;
            if (projectId == null) {
                response = restClient.get()
                        .uri(LABEL_STATS_PATH)
                        .accept(MediaType.APPLICATION_JSON)
                        .retrieve()
                        .body(DataResponse.class);
            } else {
                response = restClient.get()
                        .uri(LABEL_STATS_PATH + "?projectId={projectId}", projectId)
                        .accept(MediaType.APPLICATION_JSON)
                        .retrieve()
                        .body(DataResponse.class);
            }
            return unwrap(response, "标签统计查询失败");
        } catch (EngineSzzException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("查询 Engine 标签统计失败：{}", e.getMessage());
            throw new EngineSzzException("AI 引擎不可用：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine 标签统计响应失败", e);
            throw new EngineSzzException("解析引擎响应失败：" + e.getMessage(), e);
        }
    }

    private static String engineMessage(String message, String fallback) {
        return message != null && !message.isBlank() ? message : fallback + "（引擎未返回原因）";
    }

    /**
     * 引擎业务失败（HTTP 200 + body.code 4xx）：保留引擎状态码，
     * 由 Service 转为对应 BusinessException；未知码统一按 400。
     */
    private static EngineSzzException businessFailure(Integer engineCode, String message) {
        return businessFailure(engineCode, message, null);
    }

    private static EngineSzzException businessFailure(Integer engineCode,
                                                      String message,
                                                      String conflictTaskId) {
        int code = engineCode != null
                && (engineCode == 400 || engineCode == 404 || engineCode == 409)
                ? engineCode : 400;
        return new EngineSzzException(message, null, code, conflictTaskId);
    }

    private Map<String, Object> unwrap(DataResponse response, String fallback) {
        if (response == null) {
            throw new EngineSzzException("引擎响应为空");
        }
        if (!Integer.valueOf(200).equals(response.code())) {
            throw businessFailure(response.code(), engineMessage(response.message(), fallback));
        }
        return response.data();
    }

    /** 引擎调用失败异常；engineCode 为引擎业务状态码（400/404/409），传输层异常为 null。 */
    public static class EngineSzzException extends RuntimeException {

        private final Integer engineCode;
        /** 409 时引擎返回的进行中任务 id，用于前端接续轮询 */
        private final String conflictTaskId;

        public EngineSzzException(String message) {
            super(message);
            this.engineCode = null;
            this.conflictTaskId = null;
        }

        public EngineSzzException(String message, Throwable cause) {
            super(message, cause);
            this.engineCode = null;
            this.conflictTaskId = null;
        }

        public EngineSzzException(String message, Throwable cause, Integer engineCode) {
            super(message, cause);
            this.engineCode = engineCode;
            this.conflictTaskId = null;
        }

        public EngineSzzException(String message, Throwable cause,
                                  Integer engineCode, String conflictTaskId) {
            super(message, cause);
            this.engineCode = engineCode;
            this.conflictTaskId = conflictTaskId;
        }

        public Integer getEngineCode() {
            return engineCode;
        }

        public String getConflictTaskId() {
            return conflictTaskId;
        }
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public record StartData(@JsonProperty("taskId") String taskId,
                            @JsonProperty("status") String status) {
    }

    private record StartResponse(Integer code, String message, StartData data) {
    }

    private record TaskResponse(Integer code, String message, EngineSzzTask data) {
    }

    private record DataResponse(Integer code, String message, Map<String, Object> data) {
    }

    /** 引擎后台任务快照（snake_case，与 BackgroundTaskStore JSON 对齐）。 */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record EngineSzzTask(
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
