package com.codedefect.server.vo;

import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

/**
 * 单条缺陷预测结果视图对象（prediction_result + model_info）。
 */
@Data
public class PredictionVO {

    private Long id;

    private Long commitId;

    private Long modelId;

    private String modelName;

    private String modelCode;

    private String modelVersion;

    /** 1=缺陷 0=正常；FAILED 记录为占位 0 */
    private Integer predictionLabel;

    private BigDecimal defectProbability;

    private BigDecimal normalProbability;

    /** LOW / MEDIUM / HIGH；FAILED 记录为 UNKNOWN */
    private String riskLevel;

    private BigDecimal thresholdValue;

    private Integer inferenceTimeMs;

    /** SUCCESS / FAILED */
    private String predictionStatus;

    private String errorMessage;

    /** SHAP 解释状态：SUCCESS / FAILED / NOT_GENERATED */
    private String shapStatus;

    /** LLM 解释状态：NOT_GENERATED / SUCCESS / FAILED */
    private String explanationStatus;

    /** LLM 解释失败的实际错误信息（成功时为 null） */
    private String explanationError;

    private String llmProvider;

    private String llmModel;

    private String changeSummary;

    private String riskReason;

    /** 可能缺陷类型（库内 JSON 数组字符串，出参解析为数组） */
    private List<String> defectType;

    /** 重点风险代码（Diff 中真实存在的位置/片段） */
    private List<String> riskCode;

    /** 修改建议 */
    private List<String> modifySuggestion;

    /** 测试建议 */
    private List<String> testSuggestion;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
