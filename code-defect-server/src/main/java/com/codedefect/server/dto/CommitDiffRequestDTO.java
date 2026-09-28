package com.codedefect.server.dto;

/**
 * 发送给 FastAPI Engine 的 Commit Diff 解析请求体。
 * 对应 POST {engine.base-url}/api/engine/commits/diff。
 *
 * @param localPath  本地仓库相对路径 ./repositories/{projectKey}
 * @param commitHash 待解析的 Commit 完整 Hash
 */
public record CommitDiffRequestDTO(
        String localPath,
        String commitHash
) {
}
