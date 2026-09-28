package com.codedefect.server.dto;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonProperty;

/**
 * Engine 模型训练请求：训练参数 + 已组装好的样本列表。
 */
public record ModelTrainDTO(
        @JsonProperty("modelCode") String modelCode,
        @JsonProperty("featureVersion") String featureVersion,
        @JsonProperty("modelVersion") String modelVersion,
        @JsonProperty("testSize") Double testSize,
        @JsonProperty("randomState") Integer randomState,
        @JsonProperty("featureGroup") String featureGroup,
        @JsonProperty("splitMethod") String splitMethod,
        @JsonProperty("samples") List<TrainingSampleDTO> samples) {
}
