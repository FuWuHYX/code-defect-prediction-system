// -*- coding: utf-8 -*-
/**
 * 服务状态检测工具（浏览器端）。
 *
 * 两路来源，Manager 为主、直连仅兜底：
 *   1. Manager GET /status（首选）：七态 + 健康检查 + PID/startedAt/managed/lastError，
 *      能区分“端口在听但服务没就绪”，也能识别外部启动的进程；
 *   2. 浏览器直连探测（兜底）：Manager 不可用时，用 fetch no-cors 探测 8080/8000
 *      端口是否可连接——只能给出端口级布尔结果（status=RUNNING/STOPPED），
 *      无 PID、无健康结论，数据中用 degraded=true 明确标注，避免与 Manager
 *      结果混淆或互相覆盖。
 *
 * 注意：启动 / 停止 / 重启操作仍必须走 Manager（浏览器无法创建本机进程）。
 */
import { getManagerBase, resetManagerBase } from "@/api/managerBase";

const HOST = "127.0.0.1";
const MANAGER_TIMEOUT_MS = 4000;
const DIRECT_TIMEOUT_MS = 3000;

export const SERVICE_KEYS = [
  { key: "spring-boot", alias: "springBoot", port: 8080 },
  { key: "fast-api", alias: "fastApi", port: 8000 },
];

/** fetch 封装：超时中止 */
function fetchWithTimeout(url, options, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(url, { ...options, signal: controller.signal }).finally(() =>
    clearTimeout(timer),
  );
}

/**
 * 直连探测单个 HTTP 端口是否存活。
 * no-cors 模式不触发预检、不读响应体；对端给出任何 HTTP 响应即认为端口已监听。
 */
async function probePort(port) {
  try {
    await fetchWithTimeout(
      `http://${HOST}:${port}/`,
      { method: "GET", mode: "no-cors", cache: "no-store", redirect: "follow" },
      DIRECT_TIMEOUT_MS,
    );
    return true;
  } catch {
    return false;
  }
}

/** 直连兜底：只有端口级结论，degraded=true 提醒调用方不要覆盖 Manager 的精确状态 */
async function probeDirect() {
  const entries = await Promise.all(
    SERVICE_KEYS.map(async ({ key, port }) => {
      const alive = await probePort(port);
      return [
        key,
        {
          status: alive ? "RUNNING" : "STOPPED",
          running: alive,
          port,
          pid: null,
          startedAt: null,
          managed: null,
          health: null,
          healthUrl: null,
          lastError: null,
          operationId: null,
          degraded: true,
        },
      ];
    }),
  );
  return {
    source: "direct",
    degraded: true,
    data: Object.fromEntries(entries),
  };
}

/** 通过 Manager 获取七态快照；任何失败返回 null（交由直连兜底） */
async function probeViaManager() {
  let base;
  try {
    base = await getManagerBase();
    const res = await fetchWithTimeout(
      `${base}/status`,
      { method: "GET", cache: "no-store" },
      MANAGER_TIMEOUT_MS,
    );
    if (!res.ok) return null;
    const body = await res.json();
    if (body?.code !== 200 || !body?.data) return null;
    const raw = body.data;
    const data = {};
    for (const { key, alias, port } of SERVICE_KEYS) {
      const rt = raw[key] || raw[alias];
      data[key] = {
        status: rt?.status || (rt?.running ? "RUNNING" : "STOPPED"),
        running: rt?.running ?? rt?.status === "RUNNING",
        port: rt?.port ?? port,
        pid: rt?.pid ?? null,
        startedAt: rt?.startedAt ?? null,
        managed: rt?.managed ?? null,
        health: rt?.health ?? null,
        healthUrl: rt?.healthUrl ?? null,
        lastError: rt?.lastError ?? null,
        operationId: rt?.operationId ?? null,
        degraded: false,
      };
    }
    return { source: "manager", degraded: false, managerBase: base, data };
  } catch {
    resetManagerBase();
    return null;
  }
}

/**
 * 检测全部服务状态。
 * Manager 与直连并行竞速：Manager 成功采用其七态；不可用则退回端口级直连。
 * @returns {Promise<{source:'manager'|'direct', degraded:boolean, data:Object}>}
 */
export async function probeServices() {
  // 两路并行：Manager 成功则信息更全；直连一路保证 Manager 不可用时仍有结论
  const [viaManager, viaDirect] = await Promise.all([
    probeViaManager(),
    probeDirect(),
  ]);
  return viaManager || viaDirect;
}
