import request from '@/utils/request'

/**
 * 自动扫描与分析任务接口模块
 * 扫描为异步长任务：触发后返回 AUTO_SCAN 任务概要，前端凭 taskId 订阅 SSE 进度
 */

/**
 * 手动触发单项目自动扫描（ADMIN）
 * 同步仓库 → 增量解析 Commit → 对未预测 Commit 补预测
 * @param {number|string} id 项目ID
 */
export function triggerProjectScan(id) {
  return request.post(`/projects/${id}/scan`)
}

/**
 * 手动触发全量扫描（ADMIN，对全部已同步项目异步执行）
 */
export function runScanAll() {
  return request.post('/scan/run')
}

/**
 * 查询分析任务详情（SSE 不可用时的轮询降级通道）
 * @param {number|string} id 任务ID
 * @param {object} [config] axios 配置（轮询使用 silent 避免全局错误弹窗）
 */
export function getAnalysisTask(id, config) {
  return request.get(`/analysis-tasks/${id}`, config)
}

/**
 * 换取 SSE 订阅一次性票据（正常 JWT 鉴权，走 Authorization 头）
 * EventSource 无法自定义请求头，故先取短时效一次性票据再以 ?ticket= 建连，
 * 避免 JWT 出现在 URL / 访问日志中
 * @param {number|string} id 任务ID
 * @param {object} [config] axios 配置
 */
export function createTaskEventsTicket(id, config) {
  return request.post(`/analysis-tasks/${id}/events-ticket`, null, config)
}

/**
 * 查询最近分析任务
 * @param {{ projectId?: number|string, limit?: number }} params
 */
export function getAnalysisTasks(params) {
  return request.get('/analysis-tasks', { params })
}
