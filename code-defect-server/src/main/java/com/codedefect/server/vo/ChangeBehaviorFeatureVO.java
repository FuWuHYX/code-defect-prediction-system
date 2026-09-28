package com.codedefect.server.vo;

import lombok.Data;

/**
 * 变更行为特征 VO：修改范围 + 修改分散程度 + 历史变更 + 开发者经验。
 */
@Data
public class ChangeBehaviorFeatureVO {

    /** 修改文件数量 */
    private Integer nf;

    /** 修改目录数量 */
    private Integer nd;

    /** 修改子系统数量（第一层目录） */
    private Integer ns;

    /** 修改分布熵 */
    private Double entropy;

    /** 相关文件历史累计修改次数（求和口径） */
    private Integer nuc;

    /** 相关文件距上次修改的平均天数 */
    private Double age;

    /** 相关文件历史参与开发者数量 */
    private Integer ndev;

    /** 当前作者此前提交总数 */
    private Double exp;

    /** 当前作者近 90 天内提交数 */
    private Double rexp;

    /** 当前作者在相关子系统中的历史提交数 */
    private Double sexp;
}
