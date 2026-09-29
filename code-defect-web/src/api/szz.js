import request from '@/utils/request'

/**
 * SZZ 缺陷标注全流程接口（仅 ADMIN，后端 SecurityConfig 收口）。
 */

/**
 * 启动项目级 SZZ 后台分析
 * @param {{ projectId: number, limit?: number, minConfidence?: string,
 *          since?: string, until?: string, forceRefresh?: boolean }} data
 * @returns {Promise<{projectId: number, taskId: string}>}
 */
export function startSzzTask(data) {
  return request.post('/szz/tasks', data, {
    timeout: 30 * 1000
  })
}

/**
 * 查询 SZZ 分析任务进度（轮询）
 * @param {string} taskId
 */
export function getSzzTask(taskId) {
  return request.get(`/szz/tasks/${taskId}`)
}

/**
 * 查询项目当前活动任务（无活动任务时后端返回 data=null）
 * 用于页面重新挂载 / 409 冲突后接续轮询，而不是重新发起分析
 * @param {number} projectId
 */
export function getActiveSzzTask(projectId) {
  return request.get('/szz/tasks/active', {
    params: { projectId },
    silent: true
  })
}

/**
 * 查询项目最近 SZZ 运行历史（参数 / 候选数 / 耗时 / ETA 依据）
 * @param {number} projectId
 * @param {number} [limit=10]
 */
export function getSzzRuns(projectId, limit = 10) {
  return request.get('/szz/runs', { params: { projectId, limit } })
}

/**
 * 查询候选 / 逐行 blame 证据 / 审核状态（服务端分页 + 证据条数可调）
 * @param {{ projectId: number, confidence?: string, decision?: string,
 *          keyword?: string, page?: number, pageSize?: number,
 *          evidenceLimit?: number }} params
 * @param {object} [config] 透传 axios 配置（如 silent）
 */
export function getSzzCandidates(params, config = {}) {
  return request.get('/szz/candidates', { params, ...config })
}

/**
 * 保存审核决策（mode=review 仅试算不写库；mode=apply 写回 SZZ 正样本标签）
 * @param {{ projectId: number, mode: 'review'|'apply',
 *          decisions: Array<{commitId: number, decision: 'ACCEPT'|'REJECT', note?: string}> }} data
 */
export function submitSzzDecisions(data) {
  return request.post('/szz/apply', data, {
    timeout: 60 * 1000
  })
}

/**
 * 项目级标签计数与来源分布
 * @param {number} [projectId] 为空时查全局（引擎额外返回 dist.szz 审核漏斗；仅 ADMIN 可调）
 * @param {object} [config] Axios 配置（Dashboard 静默加载可传 { silent: true }）
 */
export function getProjectLabelStats(projectId, config = {}) {
  return request.get('/szz/labels/stats', { params: { projectId }, ...config })
}
