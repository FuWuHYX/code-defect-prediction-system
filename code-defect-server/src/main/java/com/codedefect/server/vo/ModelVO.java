package com.codedefect.server.vo;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import lombok.Data;

/**
 * 模型信息视图对象。
 */
@Data
public class ModelVO {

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
