package com.codedefect.server.vo;

import com.fasterxml.jackson.annotation.JsonFormat;
import lombok.Data;

import java.time.LocalDateTime;
import java.util.List;

/**
 * Commit 详情 VO（对应 commit_info + 代码变更统计 + 修改文件列表）。
 *
 * 文件列表使用 {@link CommitFileVO}，不携带 diffText，避免响应过大。
 */
@Data
public class CommitDiffVO {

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

    /** 修改文件列表（不含 diffText） */
    private List<CommitFileVO> files;
}
