package com.codedefect.server.vo;

import java.util.List;
import java.util.Map;

/**
 * Final Fusion Web 化训练任务进度视图（供前端轮询）。
 *
 * status：PENDING / RUNNING / SUCCESS / FAILED；
 * stage：当前阶段 key（validating / loading_embeddings / training_lr / ...）；
 * steps：分阶段步骤（key / label / status=pending|running|done）；
 * stats：训练前样本统计快照（dataset + labels）；
 * result：SUCCESS 后引擎返回的 LR / XGBOOST 两个候选模型摘要与指标；
 * error：FAILED 时的失败原因。
 */
public record FusionTrainTaskVO(
        String taskId,
        String status,
        String stage,
        Integer percent,
        String message,
        List<Step> steps,
        Map<String, Object> stats,
        Map<String, Object> result,
        String error,
        String startedAt,
        String updatedAt,
        String finishedAt) {

    public record Step(String key, String label, String status) {
    }
}
