package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * 代码缺陷预测及 LLM 解释结果表 prediction_result
 */
@Data
@TableName("prediction_result")
public class PredictionResult {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long commitId;

    private Long modelId;

    private Integer predictionLabel;

    private BigDecimal defectProbability;

    private BigDecimal normalProbability;

    private String riskLevel;

    private BigDecimal thresholdValue;

    private Integer inferenceTimeMs;

    private String predictionStatus;

    private String errorMessage;

    private String llmProvider;

    private String llmModel;

    private String changeSummary;

    private String riskReason;

    private String defectType;

    private String riskCode;

    private String modifySuggestion;

    private String testSuggestion;

    private String llmRawResponse;

    private String explanationStatus;

    private String explanationError;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
