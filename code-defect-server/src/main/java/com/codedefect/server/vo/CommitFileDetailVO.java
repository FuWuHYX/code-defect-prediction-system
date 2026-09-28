package com.codedefect.server.vo;

import lombok.Data;

/**
 * 单个 Commit 修改文件详情 VO（含真实 Git Diff 文本）。
 *
 * 二进制文件 diffText 为 null，前端提示「二进制文件无文本差异」。
 */
@Data
public class CommitFileDetailVO {

    private Long id;

    private Long commitId;

    private String oldFilePath;

    private String newFilePath;

    private String fileName;

    private String fileExtension;

    /** ADD / MODIFY / DELETE / RENAME */
    private String changeType;

    private Integer addedLines;

    private Integer deletedLines;

    /** 真实 Git Diff 文本；二进制文件为 null */
    private String diffText;
}
