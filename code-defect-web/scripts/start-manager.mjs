// -*- coding: utf-8 -*-
/**
 * npm run dev 前置启动器：自动拉起服务控制台 Manager（127.0.0.1:9080）。
 *
 * 设计要点：
 *   1. 幂等：9080 已在监听则跳过，不重复启动；
 *   2. 独立存活：detached 方式启动，Vite 退出不影响 Manager
 *      （架构要求 Manager 常驻——业务服务全停后仍能通过它拉起）；
 *   3. 零依赖：仅使用 Node 内置模块，无需安装任何包；
 *   4. 不阻塞前端：解释器缺失 / 启动失败只打印告警，Vite 照常启动。
 */
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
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
const MANAGER_PORT = 9080

/** 探测端口是否可连接（即 Manager 是否已在监听） */
function isPortOpen(port) {
  return new Promise((resolve) => {
    const socket = net.connect({ port, host: '127.0.0.1' })
    socket.once('connect', () => {
      socket.destroy()
      resolve(true)
    })
    socket.once('error', () => resolve(false))
  })
}

/** 轮询等待端口就绪，超时返回 false */
async function waitForPort(port, timeoutMs) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (await isPortOpen(port)) return true
    await new Promise((r) => setTimeout(r, 500))
  }
  return false
}

async function main() {
  if (await isPortOpen(MANAGER_PORT)) {
    console.log('[manager] 9080 已在运行，跳过启动')
    return
  }

  if (!existsSync(VENV_PYTHON)) {
    console.warn(
      `[manager] 未找到引擎虚拟环境解释器：${VENV_PYTHON}\n` +
        '          请先创建 code-defect-engine/.venv 并安装 manager/requirements.txt，本次跳过 Manager 启动'
    )
    return
  }

  console.log('[manager] 正在后台启动 Manager（127.0.0.1:9080）...')
  const child = spawn(VENV_PYTHON, [MANAGER_SCRIPT], {
    cwd: ROOT,
    detached: true, // 新进程组，脱离本启动器（进而脱离 Vite）的生命周期
    stdio: 'ignore',
    windowsHide: true
  })
  child.unref()

  if (await waitForPort(MANAGER_PORT, 6000)) {
    console.log('[manager] Manager 已就绪（9080）')
  } else {
    console.warn('[manager] Manager 在 6s 内未就绪，Vite 将继续启动；稍后可在服务中心重试检测')
  }
}

// 无论结果如何都正常退出，绝不阻塞后续 vite 启动
main().finally(() => process.exit(0))
