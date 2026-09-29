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

/**
 * 服务编排（仅管理员）：服务启动中心
 * 启动为长耗时操作（后端轮询等待端口就绪，最长 30s），
 * 因此 start/restart 单独放宽超时到 90s；silent 请求失败原因由弹窗内日志展示。
 */

/**
 * 查询 Spring Boot / FastAPI 运行状态
 * GET /api/system/services/status
 * @returns {Promise<{code:number,data:{
 *   springBoot:{running:boolean,port:number,managed:boolean,startedAt:string|null},
 *   fastApi:{running:boolean,port:number,managed:boolean,startedAt:string|null}
 * }}>}
 */
export function getServiceStatus() {
  return request.get('/system/services/status', { silent: true })
}

/**
 * 启动服务（幂等；key: 'spring-boot' | 'fast-api'）
 * POST /api/system/services/{key}/start
 * @returns {Promise<{code:number,data:{success:boolean,message:string,logs:string[]}}>}
 */
export function startService(key) {
  return request.post(`/system/services/${key}/start`, null, { silent: true, timeout: 90000 })
}

/**
 * 重启服务（key: 'spring-boot' | 'fast-api'）
 * POST /api/system/services/{key}/restart
 */
export function restartService(key) {
  return request.post(`/system/services/${key}/restart`, null, { silent: true, timeout: 90000 })
}

/**
 * 停止服务（key: 'spring-boot' | 'fast-api'）
 * POST /api/system/services/{key}/stop
 */
export function stopService(key) {
  return request.post(`/system/services/${key}/stop`, null, { silent: true, timeout: 30000 })
}

/**
 * AI Engine 托管进程运行日志快照（uvicorn 输出尾部，最多 100 行）
 * GET /api/system/services/fast-api/logs
 * @returns {Promise<{code:number,data:string[]}>}
 */
export function getEngineLogs() {
  return request.get('/system/services/fast-api/logs', { silent: true })
}
