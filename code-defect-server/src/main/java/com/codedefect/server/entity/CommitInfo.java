package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableLogic;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * Git Commit 提交信息表 commit_info
 */
@Data
@TableName("commit_info")
public class CommitInfo {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long projectId;

    private String commitHash;

    private String shortHash;

    private String parentHash;

    private String authorName;

    private String authorEmail;

    private String committerName;

    private String commitMessage;

    private LocalDateTime commitTime;

    private Integer addedLines;

    private Integer deletedLines;

    private Integer changedFiles;

    private Integer defectLabel;

    private String labelSource;

    private String riskLevel;

    private Integer analyzed;

    @TableLogic
    private Integer isDeleted;

    private LocalDateTime createTime;

    private LocalDateTime updateTime;
}
