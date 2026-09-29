package com.codedefect.server.scan;

/**
 * 单项目扫描触发结果（异步执行，立即返回任务概要）。
 *
 * @param taskId      扫描分析任务ID（AUTO_SCAN），前端据此订阅 SSE
 * @param projectId   项目ID
 * @param taskType    任务类型，固定 AUTO_SCAN
 * @param taskStatus  任务初始状态，固定 RUNNING
 * @param triggerSource 触发来源 MANUAL / SCHEDULED
 */
public record ScanTriggerVO(Long taskId,
                            Long projectId,
                            String taskType,
                            String taskStatus,
                            String triggerSource) {
}
