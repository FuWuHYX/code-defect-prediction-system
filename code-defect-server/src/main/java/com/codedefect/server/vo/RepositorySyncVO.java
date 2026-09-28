package com.codedefect.server.vo;

import lombok.Builder;
import lombok.Data;

/**
 * 仓库同步结果（返回给前端）。
 */
@Data
@Builder
public class RepositorySyncVO {

    /** 项目ID */
    private Long projectId;

    /** analysis_task 任务ID */
    private Long taskId;

    /** Engine 同步结果：SUCCESS / FAILED */
    private String status;

    /** 项目同步状态：NOT_SYNC / SYNCING / SUCCESS / FAILED */
    private String syncStatus;

    /** 实际执行的 Git 操作：CLONE / PULL */
    private String operation;

    /** 本地仓库相对路径 */
    private String localPath;

    /** 同步分支 */
    private String branch;

    /** 同步后 HEAD commit hash */
    private String headHash;

    /** 失败原因（status=FAILED 时返回） */
    private String error;
}
