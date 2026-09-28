package com.codedefect.server.dto;

/**
 * 发送给 FastAPI Engine 的特征提取请求体。
 * 对应 POST {engine.base-url}/api/engine/features/extract。
 *
 * @param projectId      项目ID
 * @param commitId       commit_info 主键
 * @param localPath      本地仓库相对路径 ./repositories/{projectKey}
 * @param commitHash     待提取特征的 Commit Hash
 * @param featureVersion 特征版本，默认 v1
 */
public record FeatureExtractDTO(
        Long projectId,
        Long commitId,
        String localPath,
        String commitHash,
        String featureVersion
) {
}
