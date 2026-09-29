package com.codedefect.server.vo;

import java.util.List;
import java.util.Map;

/**
 * SZZ 后台分析任务进度视图（供前端轮询）。
 *
 * status：PENDING / RUNNING / SUCCESS / FAILED；
 * steps：校验 → SZZ 执行 → 导出 → 汇总 四步；
 * result：SUCCESS 后引擎返回的候选数量与阶段统计；
 * error：FAILED 时的失败原因。
 */
public record SzzTaskVO(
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
