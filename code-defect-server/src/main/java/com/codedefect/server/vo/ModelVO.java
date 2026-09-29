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

    /**
     * 是否为解析器当前实际选中的线上激活模型（列表实时计算，非库字段）。
     */
    private Boolean isActivated;

    /**
     * 是否已被 prediction_result 引用（被引用模型禁止物理删除）。
     */
    private Boolean referenced;

    /**
     * 模型文件是否存在（相对路径且未配置 engine.model-dir 时不做判定，按存在处理）。
     */
    private Boolean fileExists;

    private String description;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
