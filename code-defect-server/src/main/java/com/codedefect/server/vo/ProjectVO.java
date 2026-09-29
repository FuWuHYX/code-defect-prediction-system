package com.codedefect.server.vo;

import com.fasterxml.jackson.annotation.JsonFormat;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 项目信息返回 VO
 */
@Data
public class ProjectVO {

    /** 项目ID */
    private Long id;

    /** 项目名称 */
    private String projectName;

    /** 项目唯一标识 */
    private String projectKey;

    /** 项目描述 */
    private String description;

    /** 主要开发语言 */
    private String language;

    /** Git 仓库地址 */
    private String repositoryUrl;

    /** 仓库平台：GITHUB/GITLAB/GITEE/GIT/LOCAL */
    private String repositoryProvider;

    /** 默认分析分支 */
    private String defaultBranch;

    /** 服务器本地仓库路径 */
    private String localPath;

    /** 最近同步 Commit Hash */
    private String lastSyncHash;

    /** 最近同步时间 */
    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime lastSyncTime;

    /** 同步状态：NOT_SYNC/SYNCING/SUCCESS/FAILED */
    private String syncStatus;

    /** 项目状态：CREATED/ANALYZING/COMPLETED/FAILED */
    private String status;

    /** 创建用户ID */
    private Long createdBy;

    /** 创建人用户名（created_by 为空时为 null，前端按「系统」展示） */
    private String creatorName;

    /** 创建时间 */
    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime createTime;

    /** 更新时间 */
    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime updateTime;
}
