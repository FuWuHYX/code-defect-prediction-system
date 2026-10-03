package com.codedefect.server.dto;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import lombok.Data;

/**
 * 前端发起模型训练的请求参数（均可选，缺省使用默认值）。
 * 显式传入时必须满足取值约束，由 Controller 的 @Valid 统一拦截为 400。
 */
@Data
public class ModelTrainRequestDTO {

    /** 特征版本，默认 v1 */
    @Size(max = 32, message = "特征版本长度不能超过 32")
    private String featureVersion;

    /** 测试集比例，默认 0.2；显式传入须在开区间 (0, 1) */
    @DecimalMin(value = "0.0", inclusive = false, message = "测试集比例必须大于 0")
    @DecimalMax(value = "1.0", inclusive = false, message = "测试集比例必须小于 1")
    private Double testSize;

    /** 随机种子，默认 42；须为非负整数 */
    @Min(value = 0, message = "随机种子不能为负数")
    private Integer randomState;

    /** 特征组：CODE / HISTORY / FUSION，默认 FUSION（大小写不敏感） */
    @Pattern(regexp = "(?i)^(CODE|HISTORY|FUSION)$",
            message = "特征组仅支持 CODE / HISTORY / FUSION")
    private String featureGroup;

    /** 划分方式：TIME_BASED / STRATIFIED_RANDOM，默认 TIME_BASED（大小写不敏感） */
    @Pattern(regexp = "(?i)^(TIME_BASED|STRATIFIED_RANDOM)$",
            message = "划分方式仅支持 TIME_BASED / STRATIFIED_RANDOM")
    private String splitMethod;
}
