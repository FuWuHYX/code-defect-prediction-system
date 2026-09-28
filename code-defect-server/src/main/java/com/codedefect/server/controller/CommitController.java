package com.codedefect.server.controller;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.common.Result;
import com.codedefect.server.service.CommitImportService;
import com.codedefect.server.service.CommitQueryService;
import com.codedefect.server.vo.CommitParseVO;
import com.codedefect.server.vo.CommitVO;
import jakarta.validation.constraints.NotNull;
import lombok.RequiredArgsConstructor;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Commit 历史相关接口，路径挂在项目资源下：
 * POST /api/projects/{projectId}/commits/parse  解析并入库
 * GET  /api/projects/{projectId}/commits        分页查询
 */
@RestController
@RequestMapping("/api/projects/{projectId}")
@RequiredArgsConstructor
@Validated
public class CommitController {

    private final CommitImportService commitImportService;
    private final CommitQueryService commitQueryService;

    /**
     * 解析项目仓库 Commit 历史并入库（幂等，已存在的 Commit 自动跳过）。
     */
    @PostMapping("/commits/parse")
    public Result<CommitParseVO> parseCommits(
            @PathVariable @NotNull(message = "项目ID不能为空") Long projectId) {
        return Result.success(commitImportService.parse(projectId));
    }

    /**
     * 分页查询项目 Commit 列表（按提交时间倒序）。
     */
    @GetMapping("/commits")
    public Result<PageResult<CommitVO>> pageCommits(
            @PathVariable @NotNull(message = "项目ID不能为空") Long projectId,
            @RequestParam(defaultValue = "1") Integer page,
            @RequestParam(defaultValue = "20") Integer size,
            @RequestParam(required = false) String keyword,
            @RequestParam(required = false) String author,
            @RequestParam(required = false) String riskLevel) {
        return Result.success(commitQueryService.page(projectId, page, size, keyword, author, riskLevel));
    }
}
