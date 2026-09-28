package com.codedefect.server.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import lombok.Data;

/**
 * 项目新增请求 DTO
 */
@Data
public class ProjectCreateDTO {

    @NotBlank(message = "项目名称不能为空")
    @Size(max = 150, message = "项目名称长度不能超过150")
    private String projectName;

    @NotBlank(message = "项目标识不能为空")
    @Size(max = 100, message = "项目标识长度不能超过100")
    private String projectKey;

    @Size(max = 1000, message = "项目描述长度不能超过1000")
    private String description;

    @Size(max = 50, message = "开发语言长度不能超过50")
    private String language;

    @NotBlank(message = "Git仓库地址不能为空")
    @Size(max = 500, message = "仓库地址长度不能超过500")
    private String repositoryUrl;

    /** 仓库平台：GITHUB/GITLAB/GITEE/GIT/LOCAL，默认 GIT */
    private String repositoryProvider;

    @NotBlank(message = "默认分支不能为空")
    @Size(max = 100, message = "默认分支长度不能超过100")
    private String defaultBranch;
}
