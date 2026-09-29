package com.codedefect.server.controller;

import java.util.Map;

import com.codedefect.server.audit.OperationLog;
import com.codedefect.server.common.Result;
import com.codedefect.server.dto.SzzApplyRequestDTO;
import com.codedefect.server.dto.SzzRunRequestDTO;
import com.codedefect.server.service.SzzLabelService;
import com.codedefect.server.vo.SzzApplyResultVO;
import com.codedefect.server.vo.SzzStartVO;
import com.codedefect.server.vo.SzzTaskVO;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * SZZ 缺陷标注接口（SecurityConfig 统一限定 ADMIN；项目归属由 Service 过 DataScope）。
 *
 * POST /api/szz/tasks          启动项目级 SZZ 后台分析
 * GET  /api/szz/tasks/active   查询项目当前活动任务（409 后接续轮询；必须在 {taskId} 之前声明）
 * GET  /api/szz/runs           最近运行历史
 * GET  /api/szz/tasks/{id}     查询分析进度
 * GET  /api/szz/candidates     候选 + 逐行 blame 证据 + 审核状态（分页 + 证据条数）
 * POST /api/szz/apply          审核决策保存（review 试算）/ 写回（apply）
 * GET  /api/szz/labels/stats   项目级标签计数与来源分布
 */
@Slf4j
@RestController
@RequestMapping("/api/szz")
@RequiredArgsConstructor
public class SzzLabelController {

    private final SzzLabelService szzLabelService;

    @OperationLog(operation = "SZZ_RUN", module = "LABEL", recordParams = false)
    @PostMapping("/tasks")
    public Result<SzzStartVO> startTask(@RequestBody SzzRunRequestDTO request) {
        return Result.success(szzLabelService.startRun(request));
    }

    @GetMapping("/tasks/active")
    public Result<SzzTaskVO> getActiveTask(@RequestParam Long projectId) {
        return Result.success(szzLabelService.getActiveTask(projectId));
    }

    @GetMapping("/runs")
    public Result<Map<String, Object>> runs(
            @RequestParam Long projectId,
            @RequestParam(required = false, defaultValue = "10") Integer limit) {
        int safeLimit = limit == null ? 10 : Math.max(1, Math.min(50, limit));
        return Result.success(szzLabelService.listRuns(projectId, safeLimit));
    }

    @GetMapping("/tasks/{taskId}")
    public Result<SzzTaskVO> getTask(@PathVariable String taskId) {
        return Result.success(szzLabelService.getTask(taskId));
    }

    @GetMapping("/candidates")
    public Result<Map<String, Object>> candidates(
            @RequestParam Long projectId,
            @RequestParam(required = false, defaultValue = "ALL") String confidence,
            @RequestParam(required = false, defaultValue = "ALL") String decision,
            @RequestParam(required = false, defaultValue = "") String keyword,
            @RequestParam(required = false, defaultValue = "1") Integer page,
            @RequestParam(required = false, defaultValue = "20") Integer pageSize,
            @RequestParam(required = false, defaultValue = "20") Integer evidenceLimit) {
        int p = page == null ? 1 : page;
        int ps = pageSize == null ? 20 : pageSize;
        int el = evidenceLimit == null ? 20 : evidenceLimit;
        return Result.success(szzLabelService.listCandidates(
                projectId, confidence, decision, keyword, p, ps, el));
    }

    @OperationLog(
            operation = "#request?.mode() == 'review' ? 'SZZ_REVIEW' : 'SZZ_APPLY'",
            module = "LABEL")
    @PostMapping("/apply")
    public Result<SzzApplyResultVO> apply(@Valid @RequestBody SzzApplyRequestDTO request) {
        return Result.success(szzLabelService.apply(request));
    }

    @GetMapping("/labels/stats")
    public Result<Map<String, Object>> labelStats(@RequestParam(required = false) Long projectId) {
        return Result.success(szzLabelService.labelStats(projectId));
    }
}
