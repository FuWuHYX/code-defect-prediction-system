package com.codedefect.server.vo;

import lombok.Data;

/**
 * 单个特征的 SHAP 贡献视图对象（shap_result 行）。
 */
@Data
public class ShapContributionVO {

    private String featureName;

    private String featureDisplayName;

    /** 原始特征值（shap_result.feature_value 为字符串存储）；语义聚合行为 null */
    private String featureValue;

    private Double shapValue;

    private Double absShapValue;

    private Integer rank;

    /** RISK=推向缺陷，SAFE=推向正常 */
    private String contribution;
}
