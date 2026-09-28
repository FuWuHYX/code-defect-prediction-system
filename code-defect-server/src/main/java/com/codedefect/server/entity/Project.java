package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableLogic;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * 代码项目表 project
 */
@Data
@TableName("project")
public class Project {

    @TableId(type = IdType.AUTO)
    private Long id;

    private String projectName;

    private String projectKey;

    private String description;

    private String language;

    private String repositoryUrl;

    private String repositoryProvider;

    private String defaultBranch;

    private String localPath;

    private String lastSyncHash;

    private LocalDateTime lastSyncTime;

    private String syncStatus;

    private String status;

    private Long createdBy;

    @TableLogic
    private Integer isDeleted;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
