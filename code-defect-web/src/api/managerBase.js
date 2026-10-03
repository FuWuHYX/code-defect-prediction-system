/**
 * Manager（服务控制台）基础地址发现。
 *
 * Manager 默认 8123，但端口可能被 Windows 保留段 / 其他程序（如 Nahimic）占用，
 * Manager 启动时会自动顺延端口并把实际端口写入项目根 .manager-runtime.json；
 * 该文件由 Vite 开发中间件以同源接口 GET /manager-runtime 暴露给浏览器。
 *
 * 发现顺序：开发中间件（动态实际端口）→ 默认 8123。
 * 结果在当前页面会话内缓存；Manager 进程切换端口需重启 Vite/刷新页面（低频场景）。
 */

const FALLBACK_PORT = 8123

let cachedBase = null
let inflight = null

async function discoverFromVite() {
  try {
    // 加时间戳避免缓存；2s 超时，开发服务器异常时不拖慢面板
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), 2000)
    const res = await fetch(`/manager-runtime?t=${Date.now()}`, {
      signal: controller.signal,
      cache: 'no-store',
    })
    clearTimeout(timer)
    if (!res.ok) return null
    const info = await res.json()
    const port = Number(info?.port)
    if (Number.isInteger(port) && port > 0) {
      return `http://${info.host || '127.0.0.1'}:${port}`
    }
  } catch {
    /* 非 Vite 环境 / 文件不存在：走默认端口 */
  }
  return null
}

/**
 * 获取 Manager 基础地址（带缓存）。
 * @param {{force?: boolean}} opts force=true 时重新发现（用于 Manager 重启恢复场景）
 */
export async function getManagerBase(opts = {}) {
  if (cachedBase && !opts.force) return cachedBase
  if (inflight && !opts.force) return inflight
  inflight = (async () => {
    const discovered = await discoverFromVite()
    cachedBase = discovered || `http://127.0.0.1:${FALLBACK_PORT}`
    return cachedBase
  })()
  try {
    return await inflight
  } finally {
    inflight = null
  }
}

/** 连接失败后可调用：清除缓存，下次调用重新走发现流程（适配 Manager 换端口/重启） */
export function resetManagerBase() {
  cachedBase = null
}
