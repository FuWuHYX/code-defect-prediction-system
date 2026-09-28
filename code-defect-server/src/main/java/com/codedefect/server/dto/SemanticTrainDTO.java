package com.codedefect.server.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Engine CodeBERT 语义 Baseline 训练请求：
 * 同一仓库的已标注 Commit 列表 + 与 XGBoost 实验一致的划分参数。
 * Engine 负责语义文本构建 / Embedding 缓存 / LogisticRegression 训练与模型保存。
 */
public record SemanticTrainDTO(
        @JsonProperty("modelCode") String modelCode,
        @JsonProperty("modelVersion") String modelVersion,
        @JsonProperty("testSize") Double testSize,
        @JsonProperty("randomState") Integer randomState,
        @JsonProperty("splitMethod") String splitMethod,
        @JsonProperty("localPath") String localPath,
        @JsonProperty("batchSize") Integer batchSize,
        @JsonProperty("forceRefresh") Boolean forceRefresh,
        @JsonProperty("samples") List<SemanticSampleDTO> samples) {
}
