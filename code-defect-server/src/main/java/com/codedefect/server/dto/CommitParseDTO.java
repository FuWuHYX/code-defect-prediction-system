package com.codedefect.server.dto;

/**
 * 发送给 FastAPI Engine 的 Commit 解析请求体。
 * 对应 POST {engine.base-url}/api/engine/commits/parse。
 *
 * @param projectId 项目ID
 * @param localPath 本地仓库相对路径 ./repositories/{projectKey}
 * @param branch    分支名
 * @param limit     最多读取的 Commit 数量
 */
public record CommitParseDTO(
        Long projectId,
        String localPath,
        String branch,
        Integer limit
) {
}
