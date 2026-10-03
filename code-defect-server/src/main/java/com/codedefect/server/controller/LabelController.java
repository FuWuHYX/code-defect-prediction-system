package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.LabelService;
import com.codedefect.server.vo.LabelStatsVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 标签治理接口：
 * GET  /api/labels/stats             标签分布统计（含临时标签识别，按数据范围收口）
 * POST /api/labels/cleanup-temporary 清理临时测试标签（置回 NULL，仅 ADMIN）
 */
@Slf4j
@RestController
@RequestMapping("/api/labels")
@RequiredArgsConstructor
public class LabelController {

    private final LabelService labelService;
    private final DataScopeService dataScopeService;

    /**
     * 标签治理统计：Commit 总数、各 defect_label 数量、各 label_source 数量。
     * ADMIN 全量；USER 仅统计自己可见项目，避免跨用户数据泄露。
     */
    @GetMapping("/stats")
    public Result<LabelStatsVO> stats() {
        return Result.success(labelService.stats(dataScopeService.visibleProjectIds()));
    }

    /**
     * 清理临时测试标签（label_source 为空的 defect_label 置回 NULL）。
     */
    @PostMapping("/cleanup-temporary")
    public Result<Integer> cleanupTemporary() {
        int cleared = labelService.cleanupTemporary();
        log.info("临时标签清理接口完成 cleared={}", cleared);
        return Result.success(cleared);
    }
}
