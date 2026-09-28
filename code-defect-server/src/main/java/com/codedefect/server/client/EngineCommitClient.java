package com.codedefect.server.client;

import com.codedefect.server.dto.CommitParseDTO;
import com.fasterxml.jackson.annotation.JsonFormat;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.time.LocalDateTime;
import java.util.Collections;
import java.util.List;

/**
 * Python AI 引擎（FastAPI）Commit 历史解析客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/commits/parse。
 * 引擎失败统一以 code=500 + message 描述错误，本客户端转换为
 * {@link EngineCommitException}，由上层 Service 落任务 FAILED。
 */
@Slf4j
@Component
public class EngineCommitClient {

    private static final String PARSE_PATH = "/api/engine/commits/parse";

    private final RestClient restClient;

    public EngineCommitClient(@Qualifier("engineLongRunningRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 解析 Commit 历史。
     *
     * @return 解析结果（total + commits）
     * @throws EngineCommitException 引擎不可达、响应异常或解析失败
     */
    public EngineCommitParseResult parse(CommitParseDTO request) {
        log.info("调用 Engine Commit 解析：projectId={}, branch={}, limit={}, localPath={}",
                request.projectId(), request.branch(), request.limit(), request.localPath());
        try {
            EngineCommitParseResponse response = restClient.post()
                    .uri(PARSE_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(EngineCommitParseResponse.class);

            if (response == null || response.data() == null) {
                throw new EngineCommitException("引擎 Commit 解析响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineCommitException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "Commit 解析失败（引擎未返回错误原因）");
            }
            return response.data();
        } catch (EngineCommitException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine Commit 解析失败：{}", e.getMessage());
            throw new EngineCommitException("AI 引擎不可达或解析超时：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine Commit 响应失败", e);
            throw new EngineCommitException("解析引擎 Commit 响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 引擎解析失败异常。
     */
    public static class EngineCommitException extends RuntimeException {
        public EngineCommitException(String message) {
            super(message);
        }

        public EngineCommitException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /**
     * 单条 Commit 基础信息（camelCase 与 Engine 契约一致）。
     */
    public record EngineCommit(
            @JsonProperty("commitHash") String commitHash,
            @JsonProperty("shortHash") String shortHash,
            @JsonProperty("parentHash") String parentHash,
            @JsonProperty("authorName") String authorName,
            @JsonProperty("authorEmail") String authorEmail,
            @JsonProperty("committerName") String committerName,
            @JsonProperty("commitMessage") String commitMessage,
            @JsonFormat(pattern = "yyyy-MM-dd'T'HH:mm:ss")
            @JsonProperty("commitTime") LocalDateTime commitTime
    ) {
    }

    /**
     * 解析结果 data 节点。
     */
    public record EngineCommitParseResult(
            Integer total,
            List<EngineCommit> commits
    ) {
        public List<EngineCommit> safeCommits() {
            return commits == null ? Collections.emptyList() : commits;
        }
    }

    /**
     * FastAPI 统一响应包装。
     */
    private record EngineCommitParseResponse(
            Integer code,
            String message,
            EngineCommitParseResult data
    ) {
    }
}
