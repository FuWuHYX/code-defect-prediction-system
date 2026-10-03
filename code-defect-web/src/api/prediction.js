import request from '@/utils/request'

/**
 * 在线缺陷预测模块接口
 * 前端只访问 Spring Boot（/api/predictions），由后端转发 FastAPI 并落库
 */

/**
 * 发起 / 重新发起 Final Fusion 在线预测（含 SHAP），结果 upsert 落库
 * 冷启动 CodeBERT 编码可能较慢，放宽超时
 * @param {number|string} commitId
 * @param {number} [topN] SHAP Top N（1~15），默认 10
 */
export function predictCommit(commitId, topN = 10) {
  return request.post(`/predictions/${commitId}`, {}, {
    params: { topN },
    timeout: 20 * 60 * 1000
  })
}

/**
 * 查询最近一次预测结果（静默：无记录时由页面自行提示，不弹全局错误）
 * @param {number|string} commitId
 */
export function getLatestPrediction(commitId) {
  return request.get(`/predictions/${commitId}`, { silent: true })
}

/**
 * 查询最近一次预测的 SHAP Top N 特征贡献 + 语义聚合贡献（静默）
 * @param {number|string} commitId
 * @param {number} [topN]
 */
export function getPredictionShap(commitId, topN = 10) {
  return request.get(`/predictions/${commitId}/shap`, {
    params: { topN },
    silent: true
  })
}

/**
 * 生成 / 重新生成 LLM 风险解释（更新当前 prediction_result 的 LLM 字段，
 * 不新增记录、不修改 Final Fusion 预测结论）。
 * 链路含 Fusion 推理 + SHAP + LLM 生成，超时放宽到 5 分钟。
 * 失败时后端已落 explanation_status=FAILED，页面需在 catch 后重新拉取状态。
 * @param {number|string} commitId
 * @param {number} [topN]
 */
export function generateExplanation(commitId, topN = 10) {
  return request.post(`/predictions/${commitId}/explanation`, {}, {
    params: { topN },
    timeout: 20 * 60 * 1000
  })
}
