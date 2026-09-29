package com.codedefect.server.controller;

import com.codedefect.server.audit.OperationLog;
import com.codedefect.server.common.Result;
import com.codedefect.server.security.DataScopeService;
import com.codedefect.server.service.PredictionService;
import com.codedefect.server.vo.PredictionShapVO;
import com.codedefect.server.vo.PredictionVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 缺陷预测接口（前端只与 Spring Boot 交互，不直接调用 FastAPI）：
 * POST /api/predictions/{commitId}               发起/重新发起 Final Fusion 预测并落库
 * GET  /api/predictions/{commitId}               查询最近一次预测结果（含 LLM 解释状态）
 * GET  /api/predictions/{commitId}/shap          查询 SHAP Top N 特征贡献
 * POST /api/predictions/{commitId}/explanation   生成/重新生成 LLM 风险解释并更新当前记录
 */
@Slf4j
@RestController
@RequestMapping("/api/predictions")
@RequiredArgsConstructor
public class PredictionController {

    private final PredictionService predictionService;
    private final DataScopeService dataScopeService;

    /**
     * 发起在线预测（重复调用为同一 commit+model 更新当前结果，不产生重复记录）。
     */
    @OperationLog(operation = "PREDICT", module = "PREDICTION", bizIdParam = "commitId")
    @PostMapping("/{commitId}")
    public Result<PredictionVO> predict(
            @PathVariable Long commitId,
            @RequestParam(required = false, defaultValue = "10") Integer topN) {
        dataScopeService.requireCommitAccess(commitId);
        PredictionVO vo = predictionService.predict(commitId, topN);
        log.info("预测接口完成 commitId={} status={} risk={}",
                commitId, vo.getPredictionStatus(), vo.getRiskLevel());
        return Result.success(vo);
    }

    /**
     * 查询最近一次预测结果（标签 / 概率 / 风险等级 / 模型信息）。
     */
    @GetMapping("/{commitId}")
    public Result<PredictionVO> latest(@PathVariable Long commitId) {
        dataScopeService.requireCommitAccess(commitId);
        return Result.success(predictionService.getLatest(commitId));
    }

    /**
     * 查询最近一次预测的 SHAP 解释（默认 Top 10 JIT 特征 + 语义聚合贡献）。
     */
    @GetMapping("/{commitId}/shap")
    public Result<PredictionShapVO> shap(
            @PathVariable Long commitId,
            @RequestParam(required = false, defaultValue = "10") Integer topN) {
        dataScopeService.requireCommitAccess(commitId);
        return Result.success(predictionService.getShap(commitId, topN));
    }

    /**
     * 生成 / 重新生成 LLM 风险解释（更新当前 prediction_result 的 LLM 字段，
     * 不新增记录、不修改 Final Fusion 预测结果；LLM 失败返回错误并落 FAILED 状态）。
     */
    @OperationLog(operation = "LLM_EXPLAIN", module = "PREDICTION", bizIdParam = "commitId")
    @PostMapping("/{commitId}/explanation")
    public Result<PredictionVO> explanation(
            @PathVariable Long commitId,
            @RequestParam(required = false, defaultValue = "10") Integer topN,
            @RequestParam(required = false, defaultValue = "false") Boolean refresh) {
        dataScopeService.requireCommitAccess(commitId);
        PredictionVO vo = predictionService.generateExplanation(
                commitId, topN, Boolean.TRUE.equals(refresh));
        log.info("LLM 解释接口完成 commitId={} explanationStatus={} provider={}",
                commitId, vo.getExplanationStatus(), vo.getLlmProvider());
        return Result.success(vo);
    }
}
