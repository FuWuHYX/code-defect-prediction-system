package com.codedefect.server.controller;

import java.util.List;

import com.codedefect.server.audit.OperationLog;
import com.codedefect.server.common.Result;
import com.codedefect.server.dto.ModelTrainRequestDTO;
import com.codedefect.server.service.ModelService;
import com.codedefect.server.service.SemanticModelService;
import com.codedefect.server.vo.FusionTrainTaskVO;
import com.codedefect.server.vo.ModelVO;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 模型管理接口：
 * POST /api/models/train            训练 XGBoost Baseline 并入库 model_info
 * GET  /api/models                  查询模型列表
 * POST /api/models/fusion/train     后台训练 Final Fusion（LR+XGB 两候选，ADMIN）
 * GET  /api/models/fusion/tasks/{id} 查询 Final Fusion 训练进度（ADMIN）
 * POST /api/models/{id}/activate    设为线上激活模型（ADMIN）
 * POST /api/models/{id}/enable      启用模型（ADMIN）
 * POST /api/models/{id}/disable     停用模型（ADMIN）
 * DELETE /api/models/{id}           物理删除未被引用的模型（ADMIN）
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
    @OperationLog(operation = "MODEL_TRAIN", module = "MODEL", recordParams = false)
    @PostMapping("/train")
    public Result<ModelVO> train(@RequestBody(required = false) @Valid ModelTrainRequestDTO request) {
        ModelVO vo = modelService.train(request);
        log.info("模型训练接口完成 modelId={} version={}", vo.getId(), vo.getModelVersion());
        return Result.success(vo);
    }

    /**
     * 三组特征对比实验：CODE / HISTORY / FUSION 同数据、同参数、同划分
     * 各训练一个模型，全部成功后一并写入 model_info。
     */
    @OperationLog(operation = "MODEL_COMPARE", module = "MODEL", recordParams = false)
    @PostMapping("/compare")
    public Result<List<ModelVO>> compare(@RequestBody(required = false) @Valid ModelTrainRequestDTO request) {
        List<ModelVO> models = modelService.compare(request);
        log.info("对比实验接口完成 count={}", models.size());
        return Result.success(models);
    }

    /**
     * 训练 CodeBERT Semantic Baseline：
     * 与 XGBoost 实验相同的已标注 Commit / 标签 / TIME_BASED 划分，
     * 使用 CodeBERT CLS 768 维语义向量训练独立的 LogisticRegression 分类器。
     */
    @OperationLog(operation = "SEMANTIC_TRAIN", module = "MODEL", recordParams = false)
    @PostMapping("/semantic/train")
    public Result<ModelVO> trainSemantic(@RequestBody(required = false) @Valid ModelTrainRequestDTO request) {
        ModelVO vo = semanticModelService.train(request);
        log.info("CodeBERT 语义模型训练接口完成 modelId={} version={}", vo.getId(), vo.getModelVersion());
        return Result.success(vo);
    }

    /**
     * 训练 Final Fusion 线上模型（15 维 JIT + 768 维 CodeBERT CLS = 783 维）：
     * 引擎后台线程训练，同步预检后立即返回任务 id，前端轮询
     * GET /fusion/tasks/{taskId} 获取阶段进度；产出 LR / XGBOOST 两个候选
     * 并注册 model_info（is_default=0，训练≠上线，需另行设为激活）。
     */
    @OperationLog(operation = "FUSION_TRAIN", module = "MODEL", recordParams = false)
    @PostMapping("/fusion/train")
    public Result<java.util.Map<String, String>> trainFusion() {
        String taskId = modelService.startFusionTrain();
        log.info("Final Fusion 训练任务已提交 taskId={}", taskId);
        return Result.success(java.util.Map.of("taskId", taskId));
    }

    /**
     * 查询 Final Fusion 训练任务进度（GET 不产生审计日志）。
     */
    @GetMapping("/fusion/tasks/{taskId}")
    public Result<FusionTrainTaskVO> fusionTask(@PathVariable String taskId) {
        return Result.success(modelService.getFusionTrainTask(taskId));
    }

    /**
     * 设为线上激活模型：仅合法 Final Fusion（LR/XGB）、启用中且模型文件存在时允许。
     * 指标异常 / 样本过少时首次请求返回 412 风险清单，force=true 二次确认后强制激活。
     */
    @OperationLog(operation = "MODEL_ACTIVATE", module = "MODEL", bizIdParam = "id")
    @PostMapping("/{id}/activate")
    public Result<ModelVO> activate(
            @PathVariable Long id,
            @RequestParam(required = false, defaultValue = "false") Boolean force) {
        return Result.success(modelService.activate(id, Boolean.TRUE.equals(force)));
    }

    /**
     * 启用模型（status → 1）。
     */
    @OperationLog(operation = "MODEL_ENABLE", module = "MODEL", bizIdParam = "id")
    @PostMapping("/{id}/enable")
    public Result<ModelVO> enable(@PathVariable Long id) {
        return Result.success(modelService.enable(id));
    }

    /**
     * 停用模型（status → 0）；当前线上激活模型拒绝停用。
     */
    @OperationLog(operation = "MODEL_DISABLE", module = "MODEL", bizIdParam = "id")
    @PostMapping("/{id}/disable")
    public Result<ModelVO> disable(@PathVariable Long id) {
        return Result.success(modelService.disable(id));
    }

    /**
     * 物理删除模型；已被 prediction_result 引用或当前激活的模型禁止删除。
     */
    @OperationLog(operation = "MODEL_DELETE", module = "MODEL", bizIdParam = "id")
    @DeleteMapping("/{id}")
    public Result<Void> delete(@PathVariable Long id) {
        modelService.delete(id);
        return Result.success(null);
    }

    /**
     * 查询模型列表（按创建时间倒序），含激活 / 引用 / 文件标记。
     */
    @GetMapping
    public Result<List<ModelVO>> list() {
        return Result.success(modelService.list());
    }
}
