package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * AI 预测模型信息表 model_info
 */
@Data
@TableName("model_info")
public class ModelInfo {

    @TableId(type = IdType.AUTO)
    private Long id;

    private String modelName;

    private String modelCode;

    private String modelType;

    private String modelVersion;

    private String framework;

    private String filePath;

    private String trainDataset;

    private Integer trainSamples;

    private LocalDateTime trainTime;

    private BigDecimal precisionScore;

    private BigDecimal recallScore;

    private BigDecimal f1Score;

    private BigDecimal rocAuc;

    private BigDecimal prAuc;

    private Integer isDefault;

    private Integer status;

    private String description;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
