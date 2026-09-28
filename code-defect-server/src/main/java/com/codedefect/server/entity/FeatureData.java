package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * Commit 传统代码特征表 feature_data
 */
@Data
@TableName("feature_data")
public class FeatureData {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long commitId;

    private Double la;

    private Double ld;

    /**
     * 修改前代码规模 LT。属性名避开 OGNL 保留字 lt，列名仍为 lt
     */
    @TableField("lt")
    private Double ltLoc;

    private Integer nf;

    private Integer nd;

    private Integer ns;

    private Double entropy;

    private Integer nuc;

    private Double age;

    private Integer ndev;

    private Double exp;

    private Double rexp;

    private Double sexp;

    private Double complexity;

    private Integer methodCount;

    private String extraFeatures;

    private String featureVersion;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
