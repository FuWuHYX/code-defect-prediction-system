package com.codedefect.server.vo;

import lombok.Data;

/**
 * 最近预测趋势单日聚合项（当前默认 Final Fusion 模型 + SUCCESS）。
 * 无预测的日期由服务端补 0，保证前端拿到连续日期序列。
 */
@Data
public class PredictionTrendItemVO {

    /** 日期，格式 yyyy-MM-dd */
    private String date;

    /** 当日预测总数 */
    private Long total;

    /** 当日高风险（HIGH）预测数 */
    private Long highRisk;
}
