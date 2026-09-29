import request from '@/utils/request'

/**
 * 项目管理接口模块
 * 统一走 /api/projects（开发环境由 Vite 代理到 http://localhost:8080）
 */

/**
 * 分页查询项目列表
 * @param {{ page?: number, size?: number, keyword?: string, status?: string, language?: string }} params
 */
export function getProjectList(params) {
  return request.get('/projects', { params })
}

/**
 * 查询项目详情
 * @param {number|string} id 项目ID
 * @param {object} [config] Axios 配置（如 { silent: true } 由页面自行处理 403/404）
 */
export function getProjectDetail(id, config = {}) {
  return request.get(`/projects/${id}`, config)
}

/**
 * 新增项目
 * @param {object} data 项目表单数据
 */
export function createProject(data) {
  return request.post('/projects', data)
}

/**
 * 修改项目
 * @param {number|string} id 项目ID
 * @param {object} data 项目表单数据
 */
export function updateProject(id, data) {
  return request.put(`/projects/${id}`, data)
}

/**
 * 删除项目（逻辑删除）
 * @param {number|string} id 项目ID
 */
export function deleteProject(id) {
  return request.delete(`/projects/${id}`)
}

/**
 * 同步 Git 仓库（首次 Clone，再次 Pull）
 * Clone/Pull 可能耗时较久，单独放宽超时到 5 分钟
 * @param {number|string} id 项目ID
 */
export function syncProjectRepository(id) {
  return request.post(`/projects/${id}/sync`, {}, { timeout: 5 * 60 * 1000 })
}
