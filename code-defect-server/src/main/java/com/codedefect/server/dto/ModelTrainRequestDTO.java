package com.codedefect.server.dto;

import lombok.Data;

/**
 * 前端发起模型训练的请求参数（均可选，缺省使用默认值）。
 */
@Data
public class ModelTrainRequestDTO {

    /** 特征版本，默认 v1 */
    private String featureVersion;

    /** 测试集比例，默认 0.2 */
    private Double testSize;

    /** 随机种子，默认 42 */
    private Integer randomState;

    /** 特征组：CODE / HISTORY / FUSION，默认 FUSION */
    private String featureGroup;

    /** 划分方式：TIME_BASED / STRATIFIED_RANDOM，默认 TIME_BASED */
    private String splitMethod;
}
