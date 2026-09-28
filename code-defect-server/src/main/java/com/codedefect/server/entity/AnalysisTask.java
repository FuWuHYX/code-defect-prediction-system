package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 项目代码分析任务表 analysis_task
 */
@Data
@TableName("analysis_task")
public class AnalysisTask {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long projectId;

    private Long createdBy;

    private String taskNo;

    private String taskType;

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
