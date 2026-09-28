package com.codedefect.server.vo;

import lombok.Data;

/**
 * Commit 修改文件列表项 VO（对应 commit_file 表）。
 *
 * 注意：列表场景【不携带】diffText / oldContent / newContent，
 * 避免 Commit 详情接口体积过大；点击单文件时再请求文件详情接口获取 Diff。
 */
@Data
public class CommitFileVO {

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
}
