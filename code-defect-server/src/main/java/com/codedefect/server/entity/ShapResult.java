package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * SHAP 模型可解释分析结果表 shap_result
 */
@Data
@TableName("shap_result")
public class ShapResult {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long predictionId;

    private String featureName;

    private String featureDisplayName;

    private String featureValue;

    private Double shapValue;

    private String contribution;

    private Integer rankNo;

    private LocalDateTime createTime;
}
