package com.codedefect.server.service;

import com.codedefect.server.vo.DashboardOverviewVO;
import com.codedefect.server.vo.HighRiskCommitVO;
import com.codedefect.server.vo.PredictionTrendItemVO;

import java.util.List;

/**
 * Dashboard 真实统计服务：全部由数据库聚合，不拉取全量数据。
 */
public interface DashboardService {

    /** 总览统计（项目/Commit/已分析/风险分布/平均缺陷概率/默认模型及指标） */
    DashboardOverviewVO getOverview();

    /**
     * 最近预测趋势（按日聚合，无数据日期补 0）。
     *
     * @param days 统计最近天数（1~90，默认 30）
     */
    List<PredictionTrendItemVO> getPredictionTrend(Integer days);

    /**
     * 最近高风险 Commit。
     *
     * @param limit 返回条数（1~50，默认 5）
     */
    List<HighRiskCommitVO> getHighRiskCommits(Integer limit);
}
