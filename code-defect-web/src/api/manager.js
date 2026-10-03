/**
 * 服务控制台 Manager（默认 8123，支持动态发现）API 客户端。
 *
 * 注意：这里直连 Manager（http://127.0.0.1:<port>），不走全局 axios 实例
 * （后者 baseURL 指向 8080 后端并带 401 登出逻辑，不适用于 Manager）。
 *
 * v2 变更：start/stop/restart 全部异步——接口立即返回 {operationId}，
 * 前端通过 getOperation 轮询进度与日志，不再阻塞 180s。
 */
import axios from 'axios'
import { getManagerBase, resetManagerBase } from './managerBase'

/** 连接类错误码：Manager 未运行或瞬时网络抖动 */
const CONN_ERROR_CODES = new Set([
  'ECONNREFUSED',
  'ERR_CONNECTION_REFUSED',
  'ECONNRESET',
  'ERR_CONNECTION_RESET',
  'ERR_NETWORK',
  'ETIMEDOUT',
  'ECONNABORTED',
  'ERR_CONNECTION_TIMED_OUT',
])

/** 将 axios 异常转译为友好提示（区分“Manager 没启动”与业务失败） */
function toFriendlyError(e) {
  if (CONN_ERROR_CODES.has(e?.code)) {
    return new Error(
      '无法连接服务控制台 Manager（默认端口 8123 可能未运行或被其他程序占用）。' +
        '请在项目根执行 npm run dev（会自动拉起 Manager），' +
        '或运行 .\\code-defect-engine\\.venv\\Scripts\\python.exe code-defect-engine/manager/manager.py 后重试'
    )
  }
  return new Error(e?.response?.data?.message || e?.message || '请求失败，请稍后重试')
}

/**
 * 统一请求：动态解析 Manager 地址 + 拆包 + 连接类错误自动重试。
 * 写操作在 Manager 侧幂等/带去重，重试安全。
 */
async function request(makeCall, retries = 0) {
  const baseURL = await getManagerBase()
  const client = axios.create({ baseURL, timeout: 15000 })
  try {
    const res = await makeCall(client)
    return res.data
  } catch (e) {
    if (retries > 0 && CONN_ERROR_CODES.has(e?.code)) {
      resetManagerBase() // 重试前重新发现端口（Manager 可能已重启换端口）
      await new Promise((resolve) => setTimeout(resolve, 800))
      return request(makeCall, retries - 1)
    }
    throw toFriendlyError(e)
  }
}

/** Manager 自身健康检查（区分“Manager 挂了”与“业务服务挂了”） */
export function getManagerHealth() {
  return request((c) => c.get('/health'), 1)
}

/** 两个服务的七态快照 */
export function getServiceStatus() {
  // /status 内含健康检查，给足时间
  return request((c) => c.get('/status', { timeout: 12000 }), 1)
}

/** 查询异步操作进度与日志 */
export function getOperation(operationId) {
  return request((c) => c.get(`/operations/${operationId}`, { timeout: 8000 }), 1)
}

/** 提交启动任务（全部/单个），返回 {operationId, deduplicated} */
export function startServices(key) {
  const url = key ? `/start/${key}` : '/start'
  return request((c) => c.post(url, null, { timeout: 15000 }), 1)
}

/** 提交停止任务（全部/单个） */
export function stopServices(key) {
  const url = key ? `/stop/${key}` : '/stop'
  return request((c) => c.post(url, null, { timeout: 15000 }), 1)
}

/** 提交重启任务（全部/单个；Manager 严格执行 stop→确认→start→健康检查） */
export function restartServices(key) {
  const url = key ? `/restart/${key}` : '/restart'
  return request((c) => c.post(url, null, { timeout: 15000 }), 1)
}
