package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.CommitDiffService;
import com.codedefect.server.vo.CommitDiffVO;
import com.codedefect.server.vo.CommitFileDetailVO;
import jakarta.validation.constraints.NotNull;
import lombok.RequiredArgsConstructor;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Commit 详情与代码变更（Git Diff）相关接口：
 * POST /api/commits/{id}/diff/parse   解析修改文件并入库（幂等，可重复执行）
 * GET  /api/commits/{id}              Commit 详情：基本信息 + 统计 + 修改文件列表
 * GET  /api/commit-files/{id}         单个修改文件详情（含 diffText）
 *
 * 与 {@link CommitController} 区分：后者挂在 /api/projects/{projectId} 资源下。
 *
 * <p>数据权限：Commit / 文件记录跟随所属项目，非项目所有者（USER）一律 403。</p>
 */
@RestController
@RequiredArgsConstructor
@Validated
public class CommitDetailController {

    private final CommitDiffService commitDiffService;
    private final DataScopeService dataScopeService;

    /**
     * 解析单个 Commit 的修改文件与 Git Diff，写入 commit_file 并回填 commit_info 统计。
     */
    @PostMapping("/api/commits/{id}/diff/parse")
    public Result<CommitDiffVO> parseCommitDiff(
            @PathVariable("id") @NotNull(message = "Commit ID不能为空") Long id) {
        dataScopeService.requireCommitAccess(id);
        return Result.success(commitDiffService.parseCommitDiff(id));
    }

    /**
     * 查询 Commit 详情（修改文件列表不携带 diffText，避免响应过大）。
     */
    @GetMapping("/api/commits/{id}")
    public Result<CommitDiffVO> getCommitDetail(
            @PathVariable("id") @NotNull(message = "Commit ID不能为空") Long id) {
        dataScopeService.requireCommitAccess(id);
        return Result.success(commitDiffService.getCommitDetail(id));
    }

    /**
     * 查询单个修改文件详情（前端点击文件时加载真实 Git Diff）。
     */
    @GetMapping("/api/commit-files/{id}")
    public Result<CommitFileDetailVO> getCommitFileDetail(
            @PathVariable("id") @NotNull(message = "文件ID不能为空") Long id) {
        dataScopeService.requireCommitFileAccess(id);
        return Result.success(commitDiffService.getCommitFileDetail(id));
    }
}
