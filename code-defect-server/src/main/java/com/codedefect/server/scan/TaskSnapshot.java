package com.codedefect.server.scan;

import com.codedefect.server.entity.AnalysisTask;

import java.time.LocalDateTime;

/**
 * 分析任务进度快照（SSE 事件载荷）。
 *
 * <p>由扫描编排层在每次任务进度变化时产生，经 {@link TaskProgressBus} 分发给订阅者；
 * 字段与 analysis_task 表一一对应，不加工任何业务数字。</p>
 */
public record TaskSnapshot(
        Long taskId,
        Long projectId,
        String taskType,
        String taskStatus,
        Integer progress,
        Integer totalCommits,
        Integer processedCommits,
        Integer successCommits,
        Integer failedCommits,
        String currentStage,
        String errorMessage,
        LocalDateTime startTime,
        LocalDateTime endTime,
        LocalDateTime eventTime
) {

    /** 终态状态集合：到达后 SSE 推送终态事件并关闭连接 */
    public static boolean isTerminal(String status) {
        return "SUCCESS".equals(status) || "FAILED".equals(status) || "CANCELED".equals(status);
    }

    public boolean terminal() {
        return isTerminal(taskStatus);
    }

    public static TaskSnapshot from(AnalysisTask task) {
        return new TaskSnapshot(
                task.getId(),
                task.getProjectId(),
                task.getTaskType(),
                task.getTaskStatus(),
                task.getProgress(),
                task.getTotalCommits(),
                task.getProcessedCommits(),
                task.getSuccessCommits(),
                task.getFailedCommits(),
                task.getCurrentStage(),
                task.getErrorMessage(),
                task.getStartTime(),
                task.getEndTime(),
                LocalDateTime.now()
        );
    }
}
