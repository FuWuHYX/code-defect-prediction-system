package com.codedefect.server.vo;

import lombok.Data;

/**
 * 代码特征 VO：代码修改规模 + 代码自身结构复杂程度。
 */
@Data
public class CodeFeatureVO {

    /** Lines Added 新增行数 */
    private Double la;

    /** Lines Deleted 删除行数 */
    private Double ld;

    /** Lines of Code Before Change 修改前相关源码规模 */
    private Double lt;

    /** 修改后相关源码圈复杂度近似值总和 */
    private Double complexity;

    /** 修改后相关源码方法/函数总数 */
    private Integer methodCount;
}
