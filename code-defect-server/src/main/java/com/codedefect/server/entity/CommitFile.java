package com.codedefect.server.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.Data;

import java.time.LocalDateTime;

/**
 * Commit 修改文件明细表 commit_file
 */
@Data
@TableName("commit_file")
public class CommitFile {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long commitId;

    private String oldFilePath;

    private String newFilePath;

    private String fileName;

    private String fileExtension;

    private String changeType;

    private Integer addedLines;

    private Integer deletedLines;

    private String oldContent;

    private String newContent;

    private String diffText;

    private LocalDateTime createTime;
}
