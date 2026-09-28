package com.codedefect.server.vo;

import lombok.Data;

/**
 * Dashboard 总览统计视图对象（全部由数据库聚合得出）。
 *
 * 统计口径：
 *   - projectCount / commitCount：project / commit_info 有效记录（is_deleted=0，逻辑删除自动过滤）；
 *   - analyzedCommitCount：prediction_result 中当前默认 Final Fusion 模型且
 *     prediction_status=SUCCESS 的去重 commit 数；
 *   - 风险分布 / 平均缺陷概率：仅统计默认 Fusion 模型 + SUCCESS，避免多模型重复计数。
 */
@Data
public class DashboardOverviewVO {

    private Long projectCount;

    private Long commitCount;

    private Long analyzedCommitCount;

    private Long unanalyzedCommitCount;

    private Long lowRiskCount;

    private Long mediumRiskCount;

    private Long highRiskCount;

    /** 无数据时为 0，不给 null */
    private Double averageDefectProbability;

    /** 当前默认 Final Fusion 模型及其指标；无可用模型时为 null */
    private DashboardModelVO defaultModel;

    /** 默认 Final Fusion 模型摘要（含评估指标） */
    @Data
    public static class DashboardModelVO {

        private Long modelId;

        private String modelName;

        private String modelCode;

        private String modelVersion;

        private Double f1;

        private Double rocAuc;
    }
}
