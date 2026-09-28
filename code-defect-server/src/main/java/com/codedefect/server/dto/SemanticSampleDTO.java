package com.codedefect.server.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * 传给 FastAPI 的单条语义训练样本。
 *
 * 与 XGBoost 实验使用完全相同的已治理标注 Commit（label_source 非空），
 * Engine 依据 commitHash 直接读取本地 Git 仓库构建 CodeBERT 输入；
 * commitTime（epoch 秒）仅用于 TIME_BASED 划分排序，不作为模型输入。
 */
public record SemanticSampleDTO(
        @JsonProperty("commitId") Long commitId,
        @JsonProperty("commitHash") String commitHash,
        @JsonProperty("commitTime") Long commitTime,
        @JsonProperty("label") Integer label) {
}
