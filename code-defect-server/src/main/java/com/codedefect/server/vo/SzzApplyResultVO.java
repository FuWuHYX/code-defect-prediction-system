package com.codedefect.server.vo;

import java.util.List;
import java.util.Map;

import lombok.AllArgsConstructor;
import lombok.Getter;

/**
 * SZZ 审核试算 / 写回结果。
 *
 * mode=review：wouldWrite 为预计写入数，applied 为 null（未写库）；
 * mode=apply：applied 为实际写入数，wouldWrite 为 null。
 * getProjectId() 供 OperationLogAspect 反射记录审计归属。
 */
@Getter
@AllArgsConstructor
public class SzzApplyResultVO {

    private final Long projectId;

    /** review / apply */
    private final String mode;

    private final Integer accepted;

    private final Integer rejected;

    /** review 模式：预计可写入数 */
    private final Integer wouldWrite;

    /** apply 模式：实际写入数 */
    private final Integer applied;

    /** 跳过明细（受保护标签 / 已写 SZZ / 标签冲突） */
    private final List<Map<String, Object>> skipped;

    /** 异常明细（提交不存在 / 非候选 / 守卫未命中等） */
    private final List<Map<String, Object>> errors;

    /** 写后（或试算时点）项目标签计数与来源分布 */
    private final Map<String, Object> labelStats;
}
