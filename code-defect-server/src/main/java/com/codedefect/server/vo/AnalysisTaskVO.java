package com.codedefect.server.vo;

import lombok.Data;

import java.time.LocalDateTime;

/**
 * 分析任务详情 / 列表项 VO（SSE 快照的 REST 轮询降级同源结构）。
 */
@Data
public class AnalysisTaskVO {

    private Long id;

    private Long projectId;

    /** 关联项目名称（列表 / 进度展示用） */
    private String projectName;

    private Long createdBy;

    /** 创建人用户名；系统调度（created_by 为空）时为 "system" */
    private String creatorName;

    private String taskNo;

    /** 任务类型：SYNC / FULL_ANALYSIS / AUTO_SCAN */
    private String taskType;

    /** 任务状态：PENDING/RUNNING/SUCCESS/FAILED/CANCELED */
    private String taskStatus;

    private Integer progress;

    private Integer totalCommits;

    private Integer processedCommits;

    private Integer successCommits;

    private Integer failedCommits;

    private String currentStage;

    private String errorMessage;

    private LocalDateTime startTime;

    private LocalDateTime endTime;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
