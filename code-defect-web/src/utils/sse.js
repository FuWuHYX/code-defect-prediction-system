import { getAnalysisTask, createTaskEventsTicket } from '@/api/scan'

/**
 * 分析任务进度 SSE 订阅封装。
 *
 * 设计要点：
 * - EventSource 无法自定义请求头，故先用正常 JWT 鉴权接口换取一次性短时效票据，
 *   再以 query 参数 ticket 建连（JWT 不入 URL / 访问日志）；
 * - 票据一次性：原生自动重连会复用已消费的 URL 而必然 401，故出错后关闭连接、
 *   用新票据手动重建（连续错误超过上限后降级为 3s REST 轮询）；
 * - 后端事件：snapshot（连接快照）/ progress（进度）/ complete（终态）/ heartbeat（心跳）；
 * - 轮询到终态同样回调 onTerminal，保证 UI 一定能走到 100%；
 * - 返回 { close() }，关闭弹窗 / 组件卸载时调用，停止订阅与轮询（不影响后台任务）。
 *
 * @param {number|string} taskId 分析任务ID
 * @param {object} handlers
 * @param {(snapshot:object)=>void} [handlers.onSnapshot] 连接建立快照
 * @param {(snapshot:object)=>void} [handlers.onProgress] 进度更新
 * @param {(snapshot:object)=>void} handlers.onTerminal 终态（SUCCESS/FAILED/CANCELED）
 * @param {()=>void} [handlers.onPollingFallback] 降级为轮询时回调一次
 */
export function subscribeTaskProgress(taskId, handlers) {
  const TERMINAL_STATUS = ['SUCCESS', 'FAILED', 'CANCELED']
  const MAX_TRANSPORT_ERRORS = 5
  const POLL_INTERVAL_MS = 3000
  const RECONNECT_DELAY_MS = 2000

  let eventSource = null
  let pollTimer = null
  let reconnectTimer = null
  let closed = false
  let transportErrors = 0
  let pollingNotified = false

  function isTerminal(snapshot) {
    return snapshot && TERMINAL_STATUS.includes(snapshot.taskStatus)
  }

  function parseEvent(event) {
    try {
      return JSON.parse(event.data)
    } catch (e) {
      return null
    }
  }

  function applySnapshot(snapshot) {
    if (!snapshot) return
    transportErrors = 0
    if (handlers.onSnapshot) handlers.onSnapshot(snapshot)
    if (isTerminal(snapshot)) {
      finish(snapshot)
    }
  }

  function applyProgress(snapshot) {
    if (!snapshot) return
    transportErrors = 0
    if (handlers.onProgress) handlers.onProgress(snapshot)
    if (isTerminal(snapshot)) {
      finish(snapshot)
    }
  }

  function finish(snapshot) {
    if (closed) return
    cleanup()
    closed = true
    if (handlers.onTerminal) handlers.onTerminal(snapshot)
  }

  async function pollOnce() {
    if (closed) return
    try {
      const res = await getAnalysisTask(taskId, { silent: true })
      const snapshot = res?.data
      if (!snapshot) return
      // 轮询同时驱动进度刷新
      if (handlers.onProgress) handlers.onProgress(snapshot)
      if (isTerminal(snapshot)) {
        finish(snapshot)
      }
    } catch (e) {
      // 静默重试：401 由 axios 拦截器统一处理（跳登录），网络错误下个周期继续
    }
  }

  function startPollingFallback() {
    if (closed || pollTimer) return
    stopEventSource()
    clearReconnect()
    if (!pollingNotified) {
      pollingNotified = true
      if (handlers.onPollingFallback) handlers.onPollingFallback()
    }
    pollTimer = setInterval(pollOnce, POLL_INTERVAL_MS)
    pollOnce()
  }

  function stopEventSource() {
    if (eventSource) {
      eventSource.close()
      eventSource = null
    }
  }

  function clearReconnect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
  }

  async function connect() {
    if (closed) return
    // 先用正常鉴权接口换取一次性票据（JWT 不进 URL）
    let ticket = ''
    try {
      const res = await createTaskEventsTicket(taskId, { silent: true })
      ticket = res?.data?.ticket || ''
    } catch (e) {
      // 票据获取失败（401 由拦截器统一处理）：直接降级轮询，保证 UI 仍能走到终态
      startPollingFallback()
      return
    }
    if (closed) return
    if (!ticket) {
      startPollingFallback()
      return
    }

    const url = `/api/analysis-tasks/${taskId}/events?ticket=${encodeURIComponent(ticket)}`
    eventSource = new EventSource(url)

    eventSource.addEventListener('snapshot', (event) => applySnapshot(parseEvent(event)))
    eventSource.addEventListener('progress', (event) => applyProgress(parseEvent(event)))
    eventSource.addEventListener('complete', (event) => {
      const snapshot = parseEvent(event)
      if (snapshot) {
        finish(snapshot)
      } else {
        startPollingFallback()
      }
    })
    // heartbeat 无需处理，仅用于保活
    eventSource.addEventListener('heartbeat', () => {
      transportErrors = 0
    })

    eventSource.onerror = () => {
      transportErrors += 1
      // 未达上限：关闭并用新票据重建（一次性票据无法被原生自动重连复用）
      if (transportErrors >= MAX_TRANSPORT_ERRORS) {
        startPollingFallback()
        return
      }
      stopEventSource()
      clearReconnect()
      reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS)
    }
  }

  function cleanup() {
    stopEventSource()
    clearReconnect()
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  connect()

  return {
    close() {
      if (closed) return
      closed = true
      cleanup()
    }
  }
}
