package com.codedefect.server.controller;

import com.codedefect.server.common.Result;
import com.codedefect.server.service.DashboardService;
import com.codedefect.server.vo.DashboardOverviewVO;
import com.codedefect.server.vo.HighRiskCommitVO;
import com.codedefect.server.vo.PredictionTrendItemVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * Dashboard 真实统计接口（只读聚合，不依赖 FastAPI Engine）：
 * GET /api/dashboard/overview            总览统计
 * GET /api/dashboard/prediction-trend    最近预测趋势（按日聚合，补 0）
 * GET /api/dashboard/high-risk-commits   最近高风险 Commit
 */
@Slf4j
@RestController
@RequestMapping("/api/dashboard")
@RequiredArgsConstructor
public class DashboardController {

    private final DashboardService dashboardService;

    @GetMapping("/overview")
    public Result<DashboardOverviewVO> overview() {
        return Result.success(dashboardService.getOverview());
    }

    @GetMapping("/prediction-trend")
    public Result<List<PredictionTrendItemVO>> predictionTrend(
            @RequestParam(required = false, defaultValue = "30") Integer days) {
        return Result.success(dashboardService.getPredictionTrend(days));
    }

    @GetMapping("/high-risk-commits")
    public Result<List<HighRiskCommitVO>> highRiskCommits(
            @RequestParam(required = false, defaultValue = "5") Integer limit) {
        return Result.success(dashboardService.getHighRiskCommits(limit));
    }
}
