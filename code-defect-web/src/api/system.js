import request from '@/utils/request'

/**
 * 系统状态接口模块
 * 前端只与 Spring Boot（:8080）通信，由 Vite 代理 /api 转发；
 * AI Engine 状态由 Spring Boot 内部调用 FastAPI（:8000）获得。
 *
 * 健康检查使用 silent 请求：引擎 DOWN 时后端返回 code=503 属于预期结果，
 * 不触发全局错误提示，由调用方按 data.status 渲染。
 */

/**
 * 查询 Spring Boot 后端自身健康状态
 * GET /api/system/health
 * @returns {Promise<{code:number,message:string,data:{service:string,status:string}}>}
 */
export function getBackendHealth() {
  return request.get('/system/health', { silent: true })
}

/**
 * 查询 AI Engine 健康状态（经 Spring Boot 转发 FastAPI）
 * GET /api/system/engine-health
 * @returns {Promise<{code:number,message:string,data:{service:string,status:string,llmConfigured:boolean}}>}
 * llmConfigured：LLM 自然语言解释可选增强是否已配置（仅布尔，不含 Key）
 */
export function getEngineHealth() {
  return request.get('/system/engine-health', { silent: true })
}
