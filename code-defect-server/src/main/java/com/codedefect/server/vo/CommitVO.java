package com.codedefect.server.vo;

import com.fasterxml.jackson.annotation.JsonFormat;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * Commit 提交信息 VO（对应 commit_info 表）。
 */
@Data
public class CommitVO {

    private Long id;

    private Long projectId;

    private String commitHash;

    private String shortHash;

    private String parentHash;

    private String authorName;

    private String authorEmail;

    private String committerName;

    private String commitMessage;

    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime commitTime;

    private Integer addedLines;

    private Integer deletedLines;

    private Integer changedFiles;

    /** 风险等级 HIGH / MEDIUM / LOW，本阶段未分析时为 null */
    private String riskLevel;

    /** 分析状态：0 未分析，1 已分析 */
    private Integer analyzed;

    @JsonFormat(pattern = "yyyy-MM-dd HH:mm:ss")
    private LocalDateTime createTime;
}
