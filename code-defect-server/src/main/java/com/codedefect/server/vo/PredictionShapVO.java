package com.codedefect.server.vo;

import lombok.Data;

import java.util.List;

/**
 * 单个 Commit 当前预测的 SHAP 解释视图：
 * Top N 个 JIT 结构化特征贡献 + CodeBERT 768 维语义聚合贡献。
 */
@Data
public class PredictionShapVO {

    private Long commitId;

    private Long predictionId;

    private String modelCode;

    private String modelVersion;

    private String modelName;

    /** TreeExplainer / LinearExplainer */
    private String explainerType;

    /** SHAP 值单位：LOG_ODDS */
    private String valueUnit;

    private Double baseValue;

    private Double predictionValue;

    private Double defectProbability;

    /** 实际返回的 JIT 特征条数（<= 请求 topN） */
    private Integer topN;

    /** 按 |贡献| 排名的 Top N JIT 特征 */
    private List<ShapContributionVO> contributions;

    /** CodeBERT 768 维语义贡献求和（signed） */
    private Double semanticTotalContribution;

    private Double semanticAbsContribution;

    /** 语义聚合贡献的行（featureName=CODEBERT_SEMANTIC_TOTAL） */
    private ShapContributionVO semanticFeature;
}
