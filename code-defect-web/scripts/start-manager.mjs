// -*- coding: utf-8 -*-
/**
 * npm run dev 前置启动器：自动拉起服务控制台 Manager（默认 127.0.0.1:8123）。
 *
 * 设计要点：
 *   1. 幂等：Manager 已在运行则跳过，不重复启动。
 *      发现顺序：项目根 .manager-runtime.json（Manager 端口被占用自动顺延后的实际端口）
 *               → 默认端口 8123（兼容手工直接启动、未写发现文件的情况）；
 *               两种方式都要求对端 GET /health 返回 {data.service==='manager'}，
 *               防止把占用端口的无关程序（如 Nahimic）误判为 Manager。
 *   2. 独立存活：detached 方式启动，Vite 退出不影响 Manager
 *      （架构要求 Manager 常驻——业务服务全停后仍能通过它拉起）；
 *      被 Manager 拉起的 8080/8000 同样脱离 Vite/Node 生命周期。
 *   3. 零依赖：仅使用 Node 内置模块，无需安装任何包。
 *   4. 不阻塞前端：解释器缺失 / 启动失败只打印告警，Vite 照常启动。
 */
import { spawn } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import http from 'node:http'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(HERE, '..', '..')
const IS_WIN = process.platform === 'win32'
const VENV_PYTHON = path.join(
  ROOT,
  'code-defect-engine',
  '.venv',
  IS_WIN ? path.join('Scripts', 'python.exe') : path.join('bin', 'python')
)
const MANAGER_SCRIPT = path.join(ROOT, 'code-defect-engine', 'manager', 'manager.py')
const RUNTIME_FILE = path.join(ROOT, '.manager-runtime.json')
const DEFAULT_PORT = 8123

/** TCP 层探测端口是否可连接 */
function isPortOpen(port, host = '127.0.0.1') {
  return new Promise((resolve) => {
    const socket = net.connect({ port, host })
    socket.once('connect', () => {
      socket.destroy()
      resolve(true)
    })
    socket.once('error', () => resolve(false))
  })
}

/** HTTP 层确认对端确实是本项目 Manager（防止端口上是其他程序） */
function isOurManager(port, host = '127.0.0.1') {
  return new Promise((resolve) => {
    const req = http.get({ host, port, path: '/health', timeout: 2000 }, (res) => {
      let body = ''
      res.on('data', (c) => { body += c })
      res.on('end', () => {
        try {
          const json = JSON.parse(body)
          resolve(res.statusCode === 200 && json?.data?.service === 'manager' ? json.data : false)
        } catch {
          resolve(false)
        }
      })
    })
    req.on('timeout', () => req.destroy())
    req.on('error', () => resolve(false))
  })
}

/** 读取 Manager 运行时发现文件；损坏/过期返回 null */
function readRuntimeFile() {
  try {
    const info = JSON.parse(readFileSync(RUNTIME_FILE, 'utf-8'))
    if (Number.isInteger(info.port)) return info
  } catch {
    /* 文件不存在或损坏：忽略 */
  }
  return null
}

/** 轮询等待真正的 Manager 就绪：发现文件出现 + /health 确认为本服务 */
async function waitForManager(timeoutMs) {
  const deadline = Date.now() + timeoutMs
  let lastPort = null
  while (Date.now() < deadline) {
    const info = readRuntimeFile()
    if (info?.port) lastPort = info.port
    for (const port of [lastPort, DEFAULT_PORT].filter(Boolean)) {
      if (await isOurManager(port)) return port
    }
    await new Promise((r) => setTimeout(r, 500))
  }
  return null
}

async function main() {
  // 1) 发现文件指向的实例
  const runtime = readRuntimeFile()
  if (runtime?.port && (await isOurManager(runtime.port))) {
    console.log(`[manager] Manager 已在运行（端口 ${runtime.port}），跳过启动`)
    return
  }
  // 2) 默认端口上的实例（手工启动、无发现文件）
  if (!runtime && (await isOurManager(DEFAULT_PORT))) {
    console.log('[manager] Manager 已在运行（端口 8123），跳过启动')
    return
  }
  // 3) 端口虽通但不是我们的 Manager（如被其他程序占用）→ 不做误判，交给 Manager 自行顺延
  if (runtime?.port && (await isPortOpen(runtime.port))) {
    console.warn(`[manager] 端口 ${runtime.port} 被非 Manager 程序占用，启动后将自动选择可用端口`)
  }

  if (!existsSync(VENV_PYTHON)) {
    console.warn(
      `[manager] 未找到引擎虚拟环境解释器：${VENV_PYTHON}\n` +
        '          请先创建 code-defect-engine/.venv 并安装 manager/requirements.txt，本次跳过 Manager 启动'
    )
    return
  }

  console.log('[manager] 正在后台启动 Manager（默认 127.0.0.1:8123，占用时自动顺延）...')
  const child = spawn(VENV_PYTHON, [MANAGER_SCRIPT], {
    cwd: ROOT,
    detached: true, // 新进程组，脱离本启动器（进而脱离 Vite）的生命周期
    stdio: 'ignore',
    windowsHide: true
  })
  child.unref()

  const port = await waitForManager(12000)
  if (port) {
    console.log(`[manager] Manager 已就绪（127.0.0.1:${port}）`)
  } else {
    console.warn('[manager] Manager 在 12s 内未就绪，Vite 将继续启动；稍后可在服务中心重试检测')
  }
}

// 无论结果如何都正常退出，绝不阻塞后续 vite 启动
main().finally(() => process.exit(0))
