package com.codedefect.server.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * 传给 FastAPI 的单条训练样本。
 *
 * 来自 commit_info.defect_label + feature_data(v1) 的 15 维特征；
 * commitId 仅用于链路追踪，Engine 侧不会将其作为模型输入。
 */
public record TrainingSampleDTO(
        @JsonProperty("commitId") Long commitId,
        // commit_time（epoch 秒）仅用于 TIME_BASED 划分排序，不作为模型特征
        @JsonProperty("commitTime") Long commitTime,
        @JsonProperty("label") Integer label,
        @JsonProperty("la") Double la,
        @JsonProperty("ld") Double ld,
        @JsonProperty("lt") Double lt,
        @JsonProperty("nf") Integer nf,
        @JsonProperty("nd") Integer nd,
        @JsonProperty("ns") Integer ns,
        @JsonProperty("entropy") Double entropy,
        @JsonProperty("nuc") Integer nuc,
        @JsonProperty("age") Double age,
        @JsonProperty("ndev") Integer ndev,
        @JsonProperty("exp") Double exp,
        @JsonProperty("rexp") Double rexp,
        @JsonProperty("sexp") Double sexp,
        @JsonProperty("complexity") Double complexity,
        @JsonProperty("methodCount") Integer methodCount) {
}
