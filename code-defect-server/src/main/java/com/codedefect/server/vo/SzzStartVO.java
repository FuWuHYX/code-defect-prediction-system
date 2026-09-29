package com.codedefect.server.vo;

import lombok.AllArgsConstructor;
import lombok.Getter;

/**
 * SZZ 分析启动结果（携带 projectId 供审计切面记录归属项目）。
 *
 * 使用 JavaBean 风格 getter（而非 record 访问器），
 * 因为 OperationLogAspect 通过反射调用 getProjectId() 落审计项目归属。
 */
@Getter
@AllArgsConstructor
public class SzzStartVO {

    private final Long projectId;

    private final String taskId;
}
