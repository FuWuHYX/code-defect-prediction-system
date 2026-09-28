package com.codedefect.server.vo;

import com.fasterxml.jackson.annotation.JsonFormat;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * Commit 特征详情 VO（对应 feature_data 表）。
 * 代码特征与变更行为特征分两组返回，供前端两张 Card 展示。
 */
@Data
public class FeatureVO {

    private Long id;

    private Long commitId;

    private String featureVersion;

    private CodeFeatureVO codeFeatures;

    private ChangeBehaviorFeatureVO changeBehaviorFeatures;

    /** 扩展特征 JSON 字符串（本阶段为 null） */
    private String extraFeatures;

    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime createTime;

    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime updateTime;
}
