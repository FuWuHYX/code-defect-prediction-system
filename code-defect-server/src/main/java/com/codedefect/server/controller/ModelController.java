package com.codedefect.server.controller;

import java.util.List;

import com.codedefect.server.common.Result;
import com.codedefect.server.dto.ModelTrainRequestDTO;
import com.codedefect.server.service.ModelService;
import com.codedefect.server.service.SemanticModelService;
import com.codedefect.server.vo.ModelVO;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 模型管理接口：
 * POST /api/models/train  训练 XGBoost Baseline 并入库 model_info
 * GET  /api/models        查询模型列表
 */
@Slf4j
@RestController
@RequestMapping("/api/models")
@RequiredArgsConstructor
public class ModelController {

    private final ModelService modelService;
    private final SemanticModelService semanticModelService;

    /**
     * 训练 XGBoost Baseline 模型（body 可省略，使用默认参数）。
     */
    @PostMapping("/train")
    public Result<ModelVO> train(@RequestBody(required = false) ModelTrainRequestDTO request) {
        ModelVO vo = modelService.train(request);
        log.info("模型训练接口完成 modelId={} version={}", vo.getId(), vo.getModelVersion());
        return Result.success(vo);
    }

    /**
     * 三组特征对比实验：CODE / HISTORY / FUSION 同数据、同参数、同划分
     * 各训练一个模型，全部成功后一并写入 model_info。
     */
    @PostMapping("/compare")
    public Result<List<ModelVO>> compare(@RequestBody(required = false) ModelTrainRequestDTO request) {
        List<ModelVO> models = modelService.compare(request);
        log.info("对比实验接口完成 count={}", models.size());
        return Result.success(models);
    }

    /**
     * 训练 CodeBERT Semantic Baseline：
     * 与 XGBoost 实验相同的已标注 Commit / 标签 / TIME_BASED 划分，
     * 使用 CodeBERT CLS 768 维语义向量训练独立的 LogisticRegression 分类器。
     */
    @PostMapping("/semantic/train")
    public Result<ModelVO> trainSemantic(@RequestBody(required = false) ModelTrainRequestDTO request) {
        ModelVO vo = semanticModelService.train(request);
        log.info("CodeBERT 语义模型训练接口完成 modelId={} version={}", vo.getId(), vo.getModelVersion());
        return Result.success(vo);
    }

    /**
     * 查询模型列表（按创建时间倒序）。
     */
    @GetMapping
    public Result<List<ModelVO>> list() {
        return Result.success(modelService.list());
    }
}
