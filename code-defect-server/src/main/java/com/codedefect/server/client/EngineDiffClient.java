package com.codedefect.server.client;

import com.codedefect.server.dto.CommitDiffRequestDTO;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

import java.util.Collections;
import java.util.List;

/**
 * Python AI 引擎（FastAPI）Commit Diff 解析客户端。
 *
 * 调用 POST {engine.base-url}/api/engine/commits/diff。
 * 引擎失败统一以 code=500 + message 描述错误，本客户端转换为
 * {@link EngineDiffException}，由上层 Service 处理。
 */
@Slf4j
@Component
public class EngineDiffClient {

    private static final String DIFF_PATH = "/api/engine/commits/diff";

    private final RestClient restClient;

    public EngineDiffClient(@Qualifier("engineLongRunningRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    /**
     * 请求 Engine 解析单个 Commit 的修改文件与 Git Diff。
     *
     * @throws EngineDiffException 引擎不可达、响应异常或解析失败
     */
    public EngineDiffResult parseDiff(CommitDiffRequestDTO request) {
        log.info("调用 Engine Commit Diff 解析：localPath={}, commitHash={}",
                request.localPath(), request.commitHash());
        try {
            EngineDiffResponse response = restClient.post()
                    .uri(DIFF_PATH)
                    .contentType(MediaType.APPLICATION_JSON)
                    .accept(MediaType.APPLICATION_JSON)
                    .body(request)
                    .retrieve()
                    .body(EngineDiffResponse.class);

            if (response == null || response.data() == null) {
                throw new EngineDiffException("引擎 Commit Diff 解析响应为空");
            }
            if (!Integer.valueOf(200).equals(response.code())) {
                throw new EngineDiffException(
                        response.message() != null && !response.message().isBlank()
                                ? response.message()
                                : "Commit Diff 解析失败（引擎未返回错误原因）");
            }
            return response.data();
        } catch (EngineDiffException e) {
            throw e;
        } catch (RestClientException e) {
            log.warn("调用 Engine Commit Diff 解析失败：{}", e.getMessage());
            throw new EngineDiffException("AI 引擎不可达或解析超时：" + e.getMessage(), e);
        } catch (Exception e) {
            log.error("解析 Engine Commit Diff 响应失败", e);
            throw new EngineDiffException("解析引擎 Commit Diff 响应失败：" + e.getMessage(), e);
        }
    }

    /**
     * 引擎解析失败异常。
     */
    public static class EngineDiffException extends RuntimeException {
        public EngineDiffException(String message) {
            super(message);
        }

        public EngineDiffException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    /**
     * 单个修改文件的 Diff 信息（camelCase 与 Engine 契约一致）。
     * 二进制文件 diffText 为 null，行数为 0。
     */
    public record EngineDiffFile(
            @JsonProperty("oldFilePath") String oldFilePath,
            @JsonProperty("newFilePath") String newFilePath,
            @JsonProperty("fileName") String fileName,
            @JsonProperty("fileExtension") String fileExtension,
            @JsonProperty("changeType") String changeType,
            @JsonProperty("addedLines") Integer addedLines,
            @JsonProperty("deletedLines") Integer deletedLines,
            @JsonProperty("diffText") String diffText
    ) {
    }

    /**
     * 解析结果 data 节点：整个 Commit 的统计 + 文件明细。
     */
    public record EngineDiffResult(
            @JsonProperty("commitHash") String commitHash,
            @JsonProperty("addedLines") Integer addedLines,
            @JsonProperty("deletedLines") Integer deletedLines,
            @JsonProperty("changedFiles") Integer changedFiles,
            @JsonProperty("files") List<EngineDiffFile> files
    ) {
        public List<EngineDiffFile> safeFiles() {
            return files == null ? Collections.emptyList() : files;
        }
    }

    /**
     * FastAPI 统一响应包装。
     */
    private record EngineDiffResponse(
            Integer code,
            String message,
            EngineDiffResult data
    ) {
    }
}
