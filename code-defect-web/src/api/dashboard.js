import request from '@/utils/request'

/**
 * Dashboard 真实统计接口（Spring Boot 直接聚合 MySQL，不依赖 FastAPI Engine）
 */

/**
 * 总览统计：项目/Commit/已分析/风险分布/平均缺陷概率/默认模型及 F1、ROC-AUC
 */
export function getDashboardOverview() {
  return request.get('/dashboard/overview')
}

/**
 * 最近预测趋势（按日聚合，无数据日期由后端补 0）
 * @param {number} [days] 统计最近天数（1~90，默认 30）
 */
export function getPredictionTrend(days = 30) {
  return request.get('/dashboard/prediction-trend', { params: { days } })
}

/**
 * 最近高风险 Commit（默认 Fusion 模型 + SUCCESS + HIGH，按预测时间倒序）
 * @param {number} [limit] 返回条数（1~50，默认 5）
 * @param {{silent?: boolean}} [config] 透传请求项（顶栏通知轮询使用 silent，避免失败弹全局错误）
 */
export function getHighRiskCommits(limit = 5, config = {}) {
  return request.get('/dashboard/high-risk-commits', {
    params: { limit },
    silent: config.silent
  })
}
