package com.codedefect.server.dto;

/**
 * 发送给 FastAPI Engine 的仓库同步请求体。
 * 对应 POST {engine.base-url}/api/engine/repository/sync。
 *
 * @param projectId     项目ID
 * @param repositoryUrl Git 仓库地址
 * @param branch        同步分支
 * @param localPath     本地相对路径，格式 ./repositories/{projectKey}
 */
public record RepositorySyncDTO(
        Long projectId,
        String repositoryUrl,
        String branch,
        String localPath
) {
}
