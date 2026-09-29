# -*- coding: utf-8 -*-
"""
管理员服务控制台 Manager（独立轻量服务，固定运行在 9000 端口）。

架构职责：
    唯一负责 Spring Boot(8080) 与 FastAPI(8000) 的 启动 / 停止 / 状态检测。
    Manager 完全独立于两个业务服务——即使 8080 与 8000 全部关闭，
    前端依然可以通过本 Manager 重新拉起它们（消除"服务停止后页面无法自举"的死锁）。

接口（统一返回 {code, message, data} 结构）：
    GET  /health         → Manager 自身健康检查（前端用于判断 Manager 是否存活）
    GET  /status         → 两个服务运行状态（running / pid / port）
    POST /start          → 启动两个服务（已运行的服务自动跳过，非阻塞等待就绪）
    POST /stop           → 停止两个服务（未运行的服务自动跳过）
    POST /restart        → 重启两个服务（先停止后启动）
    POST /start/{key}    → 启动单个服务（key: spring-boot | fast-api）
    POST /stop/{key}     → 停止单个服务

启动方式：
    python code-defect-engine/manager/manager.py
    （推荐使用 code-defect-engine/.venv 的 Python 解释器，依赖见 requirements.txt）
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# ============================================================================
# 配置区（按需修改；也可用环境变量覆盖，优先级：环境变量 > 此处默认值）
# ============================================================================

# 本文件位于 code-defect-engine/manager/ 下：三层 parent 回到项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent.parent          # 项目根目录

# Spring Boot 后端工作目录（含 mvnw.cmd / mvnw）
SERVER_DIR = Path(os.environ.get("MANAGER_SERVER_DIR", BASE_DIR / "code-defect-server"))
# FastAPI 引擎工作目录（含 main.py）
ENGINE_DIR = Path(os.environ.get("MANAGER_ENGINE_DIR", BASE_DIR / "code-defect-engine"))
# FastAPI 使用的 Python 解释器（推荐引擎虚拟环境，依赖齐全）
ENGINE_PYTHON = Path(os.environ.get(
    "MANAGER_ENGINE_PYTHON",
    ENGINE_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
))
# Spring Boot 启动方式：mvnw（开发）或 java -jar（生产，按需修改）
USE_SPRING_BOOT_JAR = os.environ.get("MANAGER_SPRING_BOOT_JAR", "0") == "1"
SPRING_BOOT_JAR = Path(os.environ.get(
    "MANAGER_SPRING_BOOT_JAR_PATH", SERVER_DIR / "target" / "code-defect-server-0.0.1-SNAPSHOT.jar"))

# 引擎内部鉴权 token（透传给 FastAPI 子进程，来源：项目根 .env.local 的 ENGINE_INTERNAL_TOKEN）
ROOT_ENV_FILE = BASE_DIR / ".env.local"

HOST = os.environ.get("MANAGER_HOST", "127.0.0.1")          # 生产建议 127.0.0.1（仅本机访问）
# 注意：需求原定 9000，但该端口落在 Windows 保留段 8934-9033（Hyper-V/WSL 动态保留），
# 绑定时报 WinError 10013，故默认改为紧邻的 9080（可用区间 9034-9080）。如需改回 9000：
# 先以管理员执行 `net stop winnat && net start winnat` 清除动态保留，再设置 MANAGER_PORT=9000。
PORT = int(os.environ.get("MANAGER_PORT", "9080"))
# CORS 允许来源：开发放开本机 Vite 端口；生产请收紧为确切的前端地址
CORS_ORIGINS = os.environ.get("MANAGER_CORS_ORIGINS", "*").split(",")

# 启动就绪等待上限（秒）：Spring Boot 冷启动（Maven 编译）较慢，给足时间
STARTUP_TIMEOUT_SECONDS = int(os.environ.get("MANAGER_STARTUP_TIMEOUT", "180"))
# 停止后等待端口释放上限（秒）
STOP_TIMEOUT_SECONDS = 10

SERVICES = {
    "spring-boot": {"port": 8080, "name": "Spring Boot Backend"},
    "fast-api": {"port": 8000, "name": "AI Engine / FastAPI"},
}

# ============================================================================

app = FastAPI(title="Service Manager", docs_url=None, redoc_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in CORS_ORIGINS],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# 串行化 start/stop/restart，避免并发操作同一服务
_op_lock = threading.Lock()


def _read_engine_token() -> str:
    """从项目根 .env.local 读取 ENGINE_INTERNAL_TOKEN（读取失败返回空串）。"""
    try:
        for line in ROOT_ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("ENGINE_INTERNAL_TOKEN"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return os.environ.get("ENGINE_INTERNAL_TOKEN", "")


def _spring_boot_command() -> list:
    if USE_SPRING_BOOT_JAR:
        return ["java", "-jar", str(SPRING_BOOT_JAR)]
    return (["cmd", "/c", "mvnw.cmd", "spring-boot:run"] if os.name == "nt"
            else ["./mvnw", "spring-boot:run"])


def _fastapi_command() -> list:
    return [str(ENGINE_PYTHON), "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]


def _popen_detached(cmd: list, cwd: Path, extra_env: dict | None = None) -> subprocess.Popen:
    """以脱离父进程的方式启动子进程：Manager 退出不影响已启动的服务。

    Windows: CREATE_NEW_PROCESS_GROUP + CREATE_NO_WINDOW（独立进程组、无控制台窗口）
    POSIX : start_new_session=True（新会话，脱离父进程的控制终端与生命周期）
    """
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    flags = 0
    kwargs = {}
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(
        cmd, cwd=str(cwd), env=env, creationflags=flags,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        **kwargs,
    )


def _listener_pid(port: int) -> int | None:
    """返回正在 LISTEN 该端口的进程 PID（无监听返回 None）。"""
    try:
        for conn in psutil.net_connections(kind="tcp"):
            if (conn.laddr and conn.laddr.port == port
                    and conn.status == psutil.CONN_LISTEN and conn.pid):
                return conn.pid
    except psutil.Error:
        pass
    return None


def _wait_port(port: int, timeout_seconds: int) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if _listener_pid(port) is not None:
            return True
        time.sleep(1.0)
    return False


def _wait_port_free(port: int, timeout_seconds: int) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if _listener_pid(port) is None:
            return True
        time.sleep(0.5)
    return False


def _kill_tree(pid: int) -> None:
    """终止进程及其全部子孙（mvnw/uvicorn 均为父子进程树，仅杀单个 PID 会残留）。"""
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    children = []
    try:
        children = parent.children(recursive=True)
    except psutil.Error:
        pass
    for child in children:
        try:
            child.kill()
        except psutil.Error:
            pass
    try:
        parent.kill()
    except psutil.Error:
        pass
    psutil.wait_procs(children + [parent], timeout=5)


def _service_snapshot(key: str) -> dict:
    port = SERVICES[key]["port"]
    pid = _listener_pid(port)
    started_at = None
    if pid is not None:
        try:
            started_at = psutil.Process(pid).create_time()  # epoch 秒，前端据此计算运行时长
        except psutil.Error:
            started_at = None
    return {"running": pid is not None, "port": port, "pid": pid, "startedAt": started_at}


def _start_one(key: str, logs: list) -> bool:
    """启动单个服务并等待端口就绪。返回是否最终处于运行状态。"""
    name, port = SERVICES[key]["name"], SERVICES[key]["port"]
    pid = _listener_pid(port)
    if pid is not None:
        logs.append(f"✓ {name} ({port}) 已在运行（PID={pid}），跳过启动")
        return True

    logs.append(f"→ 正在启动 {name}（端口 {port}）...")
    if key == "spring-boot":
        cmd, cwd, extra = _spring_boot_command(), SERVER_DIR, None
    else:
        cmd, cwd = _fastapi_command(), ENGINE_DIR
        token = _read_engine_token()
        extra = {"ENGINE_INTERNAL_TOKEN": token} if token else None
    try:
        _popen_detached(cmd, cwd, extra)
    except Exception as exc:  # noqa: BLE001 —— 启动失败要如实反馈给前端
        logs.append(f"✗ {name} 启动进程创建失败：{exc}")
        return False

    if _wait_port(port, STARTUP_TIMEOUT_SECONDS):
        logs.append(f"✓ {name} 启动成功，端口 {port} 已就绪")
        return True
    logs.append(f"✗ {name} 在 {STARTUP_TIMEOUT_SECONDS}s 内未完成启动，请查看服务自身日志")
    return False


def _stop_one(key: str, logs: list) -> bool:
    """停止单个服务（杀进程树并等待端口释放）。返回端口是否已释放。"""
    name, port = SERVICES[key]["name"], SERVICES[key]["port"]
    pid = _listener_pid(port)
    if pid is None:
        logs.append(f"✓ {name} 未在运行，无需停止")
        return True

    logs.append(f"→ 正在停止 {name}（PID={pid}）...")
    _kill_tree(pid)
    if _wait_port_free(port, STOP_TIMEOUT_SECONDS):
        logs.append(f"✓ {name} 已停止，端口 {port} 已释放")
        return True
    logs.append(f"✗ {name} 端口 {port} 未在 {STOP_TIMEOUT_SECONDS}s 内释放，可能存在残留进程")
    return False


def _ok(data, message: str = "ok") -> dict:
    return {"code": 200, "message": message, "data": data}


def _fail(message: str, logs: list | None = None, code: int = 500) -> dict:
    return {"code": code, "message": message,
            "data": {"success": False, "message": message, "logs": logs or []}}


@app.get("/health")
def health():
    return _ok({"service": "manager", "port": PORT})


@app.get("/status")
def status():
    data = {key: _service_snapshot(key) for key in SERVICES}
    # 兼容旧 8080 API 的字段名（springBoot / fastApi），便于前端平滑迁移
    data["springBoot"] = data["spring-boot"]
    data["fastApi"] = data["fast-api"]
    return _ok(data)


@app.post("/start")
def start_all():
    logs: list = []
    with _op_lock:
        results = {key: _start_one(key, logs) for key in SERVICES}
    ok = all(results.values())
    message = "全部服务启动成功" if ok else "部分服务未能启动，请查看日志"
    return JSONResponse(_ok({"success": ok, "message": message, "results": results, "logs": logs},
                            message), status_code=200)


@app.post("/stop")
def stop_all():
    logs: list = []
    with _op_lock:
        results = {key: _stop_one(key, logs) for key in SERVICES}
    ok = all(results.values())
    message = "全部服务已停止" if ok else "部分服务停止失败，请查看日志"
    return JSONResponse(_ok({"success": ok, "message": message, "results": results, "logs": logs},
                            message), status_code=200)


@app.post("/restart")
def restart_all():
    logs: list = []
    with _op_lock:
        stop_ok = all(_stop_one(key, logs) for key in SERVICES)
        results = {key: _start_one(key, logs) for key in SERVICES} if stop_ok else {}
    ok = stop_ok and all(results.values())
    message = "全部服务重启成功" if ok else "重启未全部完成，请查看日志"
    return JSONResponse(_ok({"success": ok, "message": message, "results": results, "logs": logs},
                            message), status_code=200)


@app.post("/start/{key}")
def start_one(key: str):
    if key not in SERVICES:
        return JSONResponse(_fail(f"未知服务: {key}"), status_code=200)
    logs: list = []
    with _op_lock:
        ok = _start_one(key, logs)
    return JSONResponse(_ok({"success": ok, "message": f"{SERVICES[key]['name']} 启动成功" if ok
                             else "启动失败，请查看日志", "results": {key: ok}, "logs": logs},
                            f"{SERVICES[key]['name']} 启动成功" if ok else "启动失败，请查看日志"),
                        status_code=200)


@app.post("/stop/{key}")
def stop_one(key: str):
    if key not in SERVICES:
        return JSONResponse(_fail(f"未知服务: {key}"), status_code=200)
    logs: list = []
    with _op_lock:
        ok = _stop_one(key, logs)
    return JSONResponse(_ok({"success": ok, "message": f"{SERVICES[key]['name']} 已停止" if ok
                             else "停止失败，请查看日志", "results": {key: ok}, "logs": logs},
                            f"{SERVICES[key]['name']} 已停止" if ok else "停止失败，请查看日志"),
                        status_code=200)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return JSONResponse(_fail(f"Manager 内部错误: {exc}"), status_code=500)


if __name__ == "__main__":
    import uvicorn

    print(f"[manager] 服务控制台 Manager 启动于 http://{HOST}:{PORT}")
    print(f"[manager] Spring Boot 目录: {SERVER_DIR}")
    print(f"[manager] FastAPI    目录: {ENGINE_DIR}（解释器: {ENGINE_PYTHON}）")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
