package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 操作审计日志表 sys_operation_log
 */
@Data
@TableName("sys_operation_log")
public class SysOperationLog {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String username;

    /** 操作类型：LOGIN/LOGOUT/PREDICT/LLM_EXPLAIN/PROJECT_SYNC/COMMIT_PARSE/MODEL_TRAIN 等 */
    private String operation;

    /** 业务模块：AUTH/PROJECT/COMMIT/PREDICTION/MODEL/SCAN */
    private String module;

    private Long projectId;

    /** 关联业务 ID（commitId/taskId/modelId 等） */
    private String bizId;

    private String requestMethod;

    private String requestUri;

    private String requestParams;

    /** SUCCESS / FAIL */
    private String resultStatus;

    private String errorMsg;

    private String ip;

    private String userAgent;

    private Long costMs;

    private LocalDateTime operationTime;
}
