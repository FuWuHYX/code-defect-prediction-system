package com.codedefect.server.controller;

import java.util.Map;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.codedefect.server.common.Result;
import com.codedefect.server.service.AnalysisService;

import lombok.RequiredArgsConstructor;

/**
 * 模型分析接口（登录可读；项目归属由 Service 过 DataScope）。
 *
 * GET /api/analysis/confusion    阈值-混淆矩阵模拟（含曲线）
 * GET /api/analysis/global-shap  全局 SHAP 特征贡献汇总
 */
@RestController
@RequestMapping("/api/analysis")
@RequiredArgsConstructor
public class AnalysisController {

    private final AnalysisService analysisService;

    @GetMapping("/confusion")
    public Result<Map<String, Object>> confusion(
            @RequestParam Long projectId,
            @RequestParam(required = false) Long modelId,
            @RequestParam(required = false, defaultValue = "0.5") Double threshold) {
        return Result.success(analysisService.confusion(projectId, modelId, threshold));
    }

    @GetMapping("/global-shap")
    public Result<Map<String, Object>> globalShap(
            @RequestParam Long projectId,
            @RequestParam(required = false) Long modelId,
            @RequestParam(required = false, defaultValue = "16") Integer topN,
            @RequestParam(required = false, defaultValue = "true") Boolean onlyLabeled) {
        return Result.success(analysisService.globalShap(projectId, modelId, topN, onlyLabeled));
    }
}
