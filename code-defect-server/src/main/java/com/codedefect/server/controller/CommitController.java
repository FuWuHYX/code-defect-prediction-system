package com.codedefect.server.controller;

import com.codedefect.server.common.PageResult;
import com.codedefect.server.common.Result;
import com.codedefect.server.security.DataScopeService;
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
    private final DataScopeService dataScopeService;

    /**
     * 解析项目仓库 Commit 历史并入库（幂等，已存在的 Commit 自动跳过）。
     */
    @com.codedefect.server.audit.OperationLog(
            operation = "COMMIT_PARSE", module = "COMMIT", projectIdParam = "projectId")
    @PostMapping("/commits/parse")
    public Result<CommitParseVO> parseCommits(
            @PathVariable @NotNull(message = "项目ID不能为空") Long projectId) {
        // 仅 ADMIN 或项目创建人可解析自己的仓库
        dataScopeService.requireProjectAccess(projectId);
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
        // 列表数据跟随项目归属：非本人项目直接 403，防止越权枚举他人 Commit
        dataScopeService.requireProjectAccess(projectId);
        return Result.success(commitQueryService.page(projectId, page, size, keyword, author, riskLevel));
    }
}
