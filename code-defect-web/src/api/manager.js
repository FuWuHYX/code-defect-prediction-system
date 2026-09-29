/**
 * 服务控制台 Manager（9080）API 客户端。
 *
 * 注意：这里直连 Manager（http://127.0.0.1:9080），不走全局 axios 实例
 * （后者 baseURL 指向 8080 后端并带 401 登出逻辑，不适用于 Manager）。
 */
import axios from 'axios'

const client = axios.create({
  // 注意：Manager 需求原定 9000，但该端口被 Windows 保留段（8934-9033）占用无法绑定，
  // 实际运行在 9080（manager.py 默认值同步修改）
  baseURL: 'http://127.0.0.1:9080',
  timeout: 15000,
})

/** 连接类错误码：可能是 Manager 未运行，也可能只是瞬时网络抖动 */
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

/** 将 axios 异常转译为友好提示 */
function toFriendlyError(e) {
  if (CONN_ERROR_CODES.has(e?.code)) {
    return new Error(
      '无法连接 Manager（端口 9080）：Manager 可能未运行，或网络瞬时抖动。' +
        '请先在项目根执行 start-all.ps1 启动 Manager，然后点击重试'
    )
  }
  return new Error(e?.response?.data?.message || e?.message || '请求失败，请稍后重试')
}

/**
 * 统一响应拆包 + 瞬时抖动自动重试。
 *
 * 背景：Manager 常驻运行时，浏览器复用的 keep-alive 连接可能被瞬时重置
 * （ERR_NETWORK），误报成「Manager 未运行」。所有写操作（start/stop/restart）
 * 在 Manager 侧均为幂等（已运行跳过 / 未运行跳过），重试安全。
 * GET 重试 2 次、写操作重试 1 次，间隔 800ms；仅对连接类错误重试。
 */
async function request(makeCall, retries = 0) {
  try {
    const res = await makeCall()
    return res.data
  } catch (e) {
    if (retries > 0 && CONN_ERROR_CODES.has(e?.code)) {
      await new Promise((resolve) => setTimeout(resolve, 800))
      return request(makeCall, retries - 1)
    }
    throw toFriendlyError(e)
  }
}

/** Manager 自身健康检查（区分「Manager 挂了」与「业务服务挂了」） */
export function getManagerHealth() {
  return request(() => client.get('/health'), 2)
}

/** 两个服务的运行状态：{ springBoot: {running, port, pid}, fastApi: {...} } */
export function getServiceStatus() {
  return request(() => client.get('/status'), 2)
}

/** 启动两个服务（已运行的跳过），等待端口就绪，耗时最长 STARTUP_TIMEOUT */
export function startAllServices() {
  return request(() => client.post('/start', null, { timeout: 200000 }), 1)
}

/** 停止两个服务 */
export function stopAllServices() {
  return request(() => client.post('/stop', null, { timeout: 60000 }), 1)
}

/** 重启两个服务（先停止后启动） */
export function restartAllServices() {
  return request(() => client.post('/restart', null, { timeout: 260000 }), 1)
}

/** 启动单个服务（key: spring-boot | fast-api） */
export function startOneService(key) {
  return request(() => client.post(`/start/${key}`, null, { timeout: 200000 }), 1)
}

/** 停止单个服务 */
export function stopOneService(key) {
  return request(() => client.post(`/stop/${key}`, null, { timeout: 60000 }), 1)
}
