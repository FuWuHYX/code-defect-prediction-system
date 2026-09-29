// -*- coding: utf-8 -*-
/**
 * 服务端口自检测工具（浏览器端，不依赖 Manager 9080）。
 *
 * 背景：浏览器没有 raw TCP 能力，但可以用 fetch 的 no-cors 模式探测 HTTP 端口：
 *   - 端口上有任何 HTTP 服务（哪怕返回 401/404/重定向）→ 得到 opaque 响应 → 判定运行中；
 *   - 端口无监听 → 连接被拒，fetch 抛错 → 判定已停止。
 *
 * 检测策略（probeServices）：
 *   Manager /status 与「直连自检测」并行发起：
 *     - Manager 在超时内响应 → 采用其结果（含 PID、startedAt，运行时长可显示）；
 *     - Manager 未运行 / 响应慢   → 采用直连自检测结果（仅 running 布尔值）。
 *   因此 9080 挂掉时，前端依然能如实展示 8080/8000 的真实状态。
 *
 * 注意：启动 / 停止 / 重启操作仍必须走 Manager（浏览器无法创建本机进程）。
 */

const HOST = '127.0.0.1'
const MANAGER_URL = `http://${HOST}:9080/status`
const MANAGER_TIMEOUT_MS = 2500
const DIRECT_TIMEOUT_MS = 3000

export const SERVICE_KEYS = [
  { key: 'spring-boot', alias: 'springBoot', port: 8080 },
  { key: 'fast-api', alias: 'fastApi', port: 8000 }
]

/** fetch 封装：超时中止 */
function fetchWithTimeout(url, options, timeoutMs) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  return fetch(url, { ...options, signal: controller.signal }).finally(() => clearTimeout(timer))
}

/**
 * 直连探测单个 HTTP 端口是否存活。
 * no-cors 模式不触发预检、不读取响应体；只要对端给出任何 HTTP 响应即成功。
 */
async function probePort(port) {
  try {
    await fetchWithTimeout(
      `http://${HOST}:${port}/`,
      { method: 'GET', mode: 'no-cors', cache: 'no-store', redirect: 'follow' },
      DIRECT_TIMEOUT_MS
    )
    return true
  } catch {
    // 连接拒绝 / 超时 / 非 HTTP 服务 → 视为未运行
    return false
  }
}

/** 直连自检测全部服务（并行），结果不含 PID/startedAt */
async function probeDirect() {
  const entries = await Promise.all(
    SERVICE_KEYS.map(async ({ key, port }) => [key, { running: await probePort(port), port, pid: null, startedAt: null }])
  )
  const data = Object.fromEntries(entries)
  return { source: 'direct', data }
}

/** 尝试通过 Manager 获取完整状态；任何失败返回 null（交由直连结果兜底） */
async function probeViaManager() {
  try {
    const res = await fetchWithTimeout(MANAGER_URL, { method: 'GET', cache: 'no-store' }, MANAGER_TIMEOUT_MS)
    if (!res.ok) return null
    const body = await res.json()
    if (body?.code !== 200 || !body?.data) return null
    // 归一化为 spring-boot / fast-api 两个键（Manager 同时提供驼峰别名）
    const raw = body.data
    const data = {}
    for (const { key, alias, port } of SERVICE_KEYS) {
      const rt = raw[key] || raw[alias]
      data[key] = {
        running: !!rt?.running,
        port: rt?.port ?? port,
        pid: rt?.pid ?? null,
        startedAt: rt?.startedAt ?? null
      }
    }
    return { source: 'manager', data }
  } catch {
    return null
  }
}

/**
 * 检测全部服务状态。
 * @returns {Promise<{source: 'manager'|'direct', data: Object}>}
 *   data['spring-boot'] / data['fast-api'] = { running, port, pid, startedAt }
 */
export async function probeServices() {
  // 两路并行竞速：Manager 成功则信息更全；否则直连结果始终可用
  const [viaManager, viaDirect] = await Promise.all([probeViaManager(), probeDirect()])
  return viaManager || viaDirect
}
