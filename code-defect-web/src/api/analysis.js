import request from '@/utils/request'

/**
 * 模型分析接口（只读）：阈值-混淆矩阵模拟与全局 SHAP 汇总，
 * 计算由 Engine 基于「每 commit 最近一次 SUCCESS 预测 + 真实标签」完成，
 * 不重新推理、不修改线上阈值。
 */

/**
 * 指定阈值下的混淆指标 + 19 点阈值曲线
 * @param {{ projectId: number, modelId?: number, threshold?: number }} params
 */
export function getConfusionMetrics(params) {
  return request.get('/analysis/confusion', { params, silent: true })
}

/**
 * 全局 SHAP 特征贡献汇总（平均绝对贡献 / 有向均值 / 正向占比）
 * @param {{ projectId: number, modelId?: number, topN?: number,
 *          onlyLabeled?: boolean }} params
 */
export function getGlobalShap(params) {
  return request.get('/analysis/global-shap', { params, silent: true })
}
