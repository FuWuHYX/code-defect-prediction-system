/**
 * API 接口模块统一出口
 *
 * 约定：
 * - 所有接口请求统一使用 @/utils/request 中封装好的 Axios 实例
 * - 按业务域拆分模块（project.js / commit.js / prediction.js ...），
 *   并在此处 re-export
 * - 当前阶段为基础骨架，暂不实现真实接口调用
 *
 * 示例：
 * import request from '@/utils/request'
 * export const getProjectList = (params) => request.get('/projects', { params })
 */
export {}
