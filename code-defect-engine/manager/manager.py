# -*- coding: utf-8 -*-
"""
管理员服务控制台 Manager（独立轻量服务，默认 8123 端口）。

架构职责（保持不变）：
    唯一负责 Spring Boot(8080) 与 FastAPI(8000) 的 启动 / 停止 / 状态检测。
    Manager 完全独立于两个业务服务——即使 8080 与 8000 全部关闭，
    前端依然可以通过本 Manager 重新拉起它们（消除“服务停止后页面无法自举”的死锁）。

本版稳定性改造要点：
    1. 健康检查不再只看端口：
       - Spring Boot 优先 GET /actuator/health，失败回退 GET /api/system/health；
       - FastAPI 使用免内部鉴权的 GET /api/engine/health；
       - 端口可连接 ≠ 服务就绪，必须拿到 HTTP 200 + status=UP 才标记 RUNNING。
    2. 七态模型：STOPPED / STARTING / HEALTH_CHECKING / RUNNING / STOPPING /
       FAILED / UNKNOWN。
    3. 进程台账：优先停止 Manager 自己拉起并记录的进程树；对“外部启动”的监听
       进程先做身份校验（java+spring-boot / python+uvicorn main:app），无法确认
       时拒绝停止，避免按端口 PID 误杀其他程序（如默认端口被 Nahimic 占用这类情况）。
    4. 优雅停止优先：POSIX 发 SIGTERM；Windows 对自有进程组发 CTRL_BREAK_EVENT；
       宽限期内未退出再 psutil 递归强杀进程树，并等待端口释放。
    5. 启动 / 停止 / 重启全部异步执行，立即返回 operationId，前端轮询
       GET /operations/{id} 获取阶段进度与日志，不再长时间阻塞 HTTP 请求。
    6. 串行执行锁 + 同键操作去重：重复点击不会产生重复进程。
    7. 端口避让：8123 被占用（如 Windows 保留段 / Nahimic）时自动顺延端口，
       并把实际端口写入项目根 .manager-runtime.json，供 start-manager.mjs /
       Vite 开发中间件 / 前端发现。

接口（统一返回 {code, message, data} 结构）：
    GET  /health                 Manager 自身健康检查
    GET  /status                 两个服务的七态快照（含 pid/startedAt/managed/health）
    POST /start                  异步启动两个服务 -> {operationId}
    POST /stop                   异步停止两个服务 -> {operationId}
    POST /restart                异步重启（stop→确认停止→start→健康检查）
    POST /start/{key}            异步启动单个（key: spring-boot | fast-api）
    POST /stop/{key}             异步停止单个
    POST /restart/{key}          异步重启单个
    GET  /operations/{id}        查询异步操作进度与日志

启动方式：
    python code-defect-engine/manager/manager.py
    （推荐使用 code-defect-engine/.venv 的 Python 解释器；仅依赖 fastapi/uvicorn/psutil，
      HTTP 健康检查使用标准库 urllib，不引入新依赖）
"""

import atexit
import ctypes
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import psutil
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# ============================================================================
# 集中配置区（环境变量优先；8080/8000/健康路径/超时均在此处，不在逻辑中散落硬编码）
# ============================================================================

# 本文件位于 code-defect-engine/manager/ 下：三层 parent 回到项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent.parent

SERVER_DIR = Path(os.environ.get("MANAGER_SERVER_DIR", BASE_DIR / "code-defect-server"))
ENGINE_DIR = Path(os.environ.get("MANAGER_ENGINE_DIR", BASE_DIR / "code-defect-engine"))
ENGINE_PYTHON = Path(os.environ.get(
    "MANAGER_ENGINE_PYTHON",
    ENGINE_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"),
))
USE_SPRING_BOOT_JAR = os.environ.get("MANAGER_SPRING_BOOT_JAR", "0") == "1"
SPRING_BOOT_JAR = Path(os.environ.get(
    "MANAGER_SPRING_BOOT_JAR_PATH", SERVER_DIR / "target" / "code-defect-server-0.0.1-SNAPSHOT.jar"))

ROOT_ENV_FILE = BASE_DIR / ".env.local"

HOST = os.environ.get("MANAGER_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("MANAGER_PORT", "8123"))
# 默认端口被占用时自动顺延的上限（8123 起最多试 21 个端口）；实际端口写入运行时发现文件
MAX_PORT_TRIES = int(os.environ.get("MANAGER_MAX_PORT_TRIES", "21"))
CORS_ORIGINS = os.environ.get("MANAGER_CORS_ORIGINS", "*").split(",")

# 启动等待上限：Spring Boot 冷启动（Maven 编译）较慢
STARTUP_TIMEOUT_SECONDS = int(os.environ.get("MANAGER_STARTUP_TIMEOUT", "180"))
# 优雅停止宽限期（SIGTERM / CTRL_BREAK 后等待端口释放）
GRACEFUL_STOP_SECONDS = int(os.environ.get("MANAGER_GRACEFUL_STOP", "20"))
# 强杀后等待端口释放上限
FORCE_STOP_SECONDS = int(os.environ.get("MANAGER_FORCE_STOP", "10"))
# 单次健康检查 HTTP 超时
HEALTH_HTTP_TIMEOUT = float(os.environ.get("MANAGER_HEALTH_TIMEOUT", "2.5"))
# /status 被动探测时健康结果的短暂缓存，避免高频检测打爆业务服务
HEALTH_CACHE_TTL = 2.0
# 轮询间隔
POLL_INTERVAL = 1.0

# 运行时发现文件（前端经 Vite 开发中间件读取）与子进程日志目录
RUNTIME_FILE = BASE_DIR / ".manager-runtime.json"
LOG_DIR = BASE_DIR / ".manager-logs"
LOG_KEEP_PER_SERVICE = 8

# ----------------------------------------------------------------------------
# 七态
# ----------------------------------------------------------------------------
STOPPED = "STOPPED"
STARTING = "STARTING"
HEALTH_CHECKING = "HEALTH_CHECKING"
RUNNING = "RUNNING"
STOPPING = "STOPPING"
FAILED = "FAILED"
UNKNOWN = "UNKNOWN"

# 操作占用态：此时 /status 以操作态为准，被动检测不得覆盖
BUSY_STATES = (STARTING, HEALTH_CHECKING, STOPPING)


def _svc(port, name, health_urls, log_prefix):
    return {
        "name": name,
        "port": port,
        "health_urls": health_urls,
        "log_prefix": log_prefix,
    }


# 健康检查路径按优先级排列：Spring Boot 首选 actuator，不可用时回退现有公开探活端点
SERVICES = {
    "spring-boot": _svc(
        8080,
        "Spring Boot Backend",
        [
            "http://127.0.0.1:8080/actuator/health",
            "http://127.0.0.1:8080/api/system/health",
        ],
        "spring-boot",
    ),
    "fast-api": _svc(
        8000,
        "AI Engine / FastAPI",
        [
            "http://127.0.0.1:8000/health",
            "http://127.0.0.1:8000/api/engine/health",
        ],
        "fast-api",
    ),
}
# start-all / restart-all 的严格执行顺序（后端先就绪）
SERVICE_ORDER = ["spring-boot", "fast-api"]

# ============================================================================

app = FastAPI(title="Service Manager", docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in CORS_ORIGINS],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# 所有变更类操作（start/stop/restart）串行执行，杜绝并发竞态
_exec_lock = threading.Lock()
# 运行时台账与操作记录的读写锁
_state_lock = threading.RLock()


@dataclass
class Operation:
    id: str
    op_type: str                       # start / stop / restart
    targets: list
    status: str = "running"            # running / success / failed
    success: bool = False
    message: str = ""
    logs: list = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    log_count: int = 0


@dataclass
class ServiceRuntime:
    key: str
    status: str = STOPPED
    # Manager 自己拉起的子进程与根 PID；外部启动时为 None
    popen: subprocess.Popen | None = None
    managed_pid: int | None = None
    # 当前监听 PID（每次快照刷新）、是否 Manager 托管、启动时刻、最近错误
    listener_pid: int | None = None
    managed: bool = False
    started_at: float | None = None
    health: str = "UNCHECKED"          # UP / DOWN / UNCHECKED
    health_url: str | None = None
    last_error: str | None = None
    op_id: str | None = None
    updated_at: float = field(default_factory=time.time)


_runtimes: dict[str, ServiceRuntime] = {k: ServiceRuntime(k) for k in SERVICES}
_operations: dict[str, Operation] = {}
_health_cache: dict[str, tuple[float, tuple]] = {}


# ============================================================================
# 工具函数
# ============================================================================

def _now_hms() -> str:
    return time.strftime("%H:%M:%S", time.localtime())


def _append_log(op: Operation | None, text: str) -> None:
    """向操作追加一条带时间戳的日志（操作记录同时用于前端轮询展示）。"""
    if op is None:
        return
    line = f"{_now_hms()} {text}"
    with _state_lock:
        op.logs.append(line)
        op.log_count = len(op.logs)
        op.updated_at = time.time()


def _set_status(key: str, status: str, **kw) -> None:
    with _state_lock:
        rt = _runtimes[key]
        rt.status = status
        rt.updated_at = time.time()
        for k, v in kw.items():
            setattr(rt, k, v)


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


def _prepare_log_file(key: str) -> Path:
    """生成子进程 stdout/stderr 落盘路径并清理旧日志（启动失败时据此排查首条致命错误）。"""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{SERVICES[key]['log_prefix']}-{time.strftime('%Y%m%d-%H%M%S')}.log"
    try:
        old = sorted(LOG_DIR.glob(f"{SERVICES[key]['log_prefix']}-*.log"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in old[LOG_KEEP_PER_SERVICE:]:
            stale.unlink(missing_ok=True)
    except OSError:
        pass
    return path


def _popen_detached(cmd: list, cwd: Path, extra_env: dict | None = None,
                    log_path: Path | None = None) -> subprocess.Popen:
    """以脱离父进程的方式启动子进程：Manager 退出不影响已启动的服务。

    Windows: CREATE_NEW_PROCESS_GROUP（便于后续 CTRL_BREAK_EVENT 优雅停止）
             + CREATE_NO_WINDOW；并尝试 CREATE_BREAKAWAY_FROM_JOB 脱离当前
             Windows 作业对象——否则在 Windows Terminal / 作业宿主中，Manager
             所在作业关闭时会级联杀掉它拉起的 8080/8000（作业不允许逃逸时
             捕获 WinError 5 回退普通标志）。
    POSIX: start_new_session=True。
    """
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    kwargs = {}
    startupinfo = None
    if os.name == "nt":
        # 为子进程新建一个【隐藏】专用控制台：
        #   - 专用控制台只有本服务进程树挂在上面，后续可安全地 AttachConsole 注入
        #     CTRL_C，实现与 Ctrl+C 等价的优雅停止（JVM 走 ShutdownHook、uvicorn 关连接）；
        #   - SW_HIDE 保证 Windows 11 上不弹窗、不抢焦点；
        #   - CREATE_BREAKAWAY_FROM_JOB 让 8080/8000 脱离 Manager 所在作业对象，
        #     Manager 退出/被杀时不被级联终止（作业不允许逃逸时回退普通标志）。
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0  # SW_HIDE
        base_flags = subprocess.CREATE_NEW_CONSOLE
        flags = base_flags | getattr(signal, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
        kwargs["startupinfo"] = startupinfo
    else:
        flags = 0
        kwargs["start_new_session"] = True

    def _spawn(creationflags: int) -> subprocess.Popen:
        # 文件句柄作为 stdio 交给子进程继承；Popen 返回后父端即可关闭（子进程持有继承句柄）
        with open(log_path, "wb") if log_path else _null_sink() as sink:
            return subprocess.Popen(
                cmd, cwd=str(cwd), env=env, creationflags=creationflags,
                stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                close_fds=True, **kwargs,
            )

    if os.name == "nt":
        try:
            return _spawn(flags)
        except PermissionError:
            # 当前作业不允许 breakaway（WinError 5）：退回新隐藏控制台方式
            return _spawn(base_flags)
    return _spawn(flags)


class _null_sink:
    def __enter__(self):
        return subprocess.DEVNULL

    def __exit__(self, *exc):
        return False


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


def _wait_port_listening(port: int, deadline: float) -> bool:
    while time.monotonic() < deadline:
        if _listener_pid(port) is not None:
            return True
        time.sleep(POLL_INTERVAL)
    return False


def _wait_port_free(port: int, timeout_seconds: float) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if _listener_pid(port) is None:
            return True
        time.sleep(0.5)
    return False


def _http_health(url: str) -> tuple[str, str]:
    """探测单个健康 URL，返回 (state, detail)。

    state: UP（200 且 status=UP）/ DOWN（连上了但明确不健康/鉴权/404）/
           UNREACHABLE（连接被拒，端口未就绪）。
    """
    req = urllib.request.Request(url, headers={"User-Agent": "service-manager/2.0"})
    try:
        with urllib.request.urlopen(req, timeout=HEALTH_HTTP_TIMEOUT) as resp:
            body = resp.read().decode("utf-8", "ignore")
            status_code = resp.status
    except urllib.error.HTTPError as e:
        # 404 = 该健康端点不存在（交给下一个候选 URL）；401/403 视为不健康配置
        if e.code in (404, 405):
            return "DOWN", f"{url} 不存在(HTTP {e.code})"
        if e.code == 503:
            return "DOWN", f"{url} 返回 503（服务或其依赖不可用）"
        return "DOWN", f"{url} HTTP {e.code}"
    except (urllib.error.URLError, ConnectionError, OSError, TimeoutError) as e:
        reason = getattr(e, "reason", e)
        msg = str(reason)
        if isinstance(reason, ConnectionRefusedError) or "refused" in msg.lower() \
                or "拒绝" in msg:
            return "UNREACHABLE", f"{url} 连接被拒绝"
        return "UNREACHABLE", f"{url} 不可达：{msg}"

    if status_code != 200:
        return "DOWN", f"{url} HTTP {status_code}"
    # 兼容两种响应体：actuator {"status":"UP"}；业务 Result {"code":200,"data":{"status":"UP"}}
    try:
        payload = json.loads(body) if body.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    health_status = payload.get("status")
    if health_status is None and isinstance(payload.get("data"), dict):
        health_status = payload["data"].get("status")
    if isinstance(health_status, str) and health_status.upper() == "UP":
        return "UP", "UP"
    return "DOWN", f"{url} 响应非 UP：{body[:120]}"


def _check_health(key: str, use_cache: bool = False) -> tuple[str, str, str | None]:
    """按优先级依次尝试该服务配置的健康 URL，返回 (state, detail, url_used)。"""
    if use_cache:
        cached = _health_cache.get(key)
        if cached and time.monotonic() - cached[0] < HEALTH_CACHE_TTL:
            return cached[1]
    last_detail = "未配置健康检查地址"
    for url in SERVICES[key]["health_urls"]:
        state, detail = _http_health(url)
        if state == "UP":
            result = ("UP", "UP", url)
            _health_cache[key] = (time.monotonic(), result)
            return result
        last_detail = detail
        # 连接被拒说明端口还没起，后续候选 URL 结果相同，无需再试
        if state == "UNREACHABLE" and "拒绝" in detail:
            break
    result = ("DOWN", last_detail, None)
    _health_cache[key] = (time.monotonic(), result)
    return result


def _tree_pids(root_pid: int) -> list[int]:
    try:
        parent = psutil.Process(root_pid)
        return [p.pid for p in parent.children(recursive=True)]
    except psutil.Error:
        return []


def _looks_like_service(key: str, pid: int) -> tuple[bool, str]:
    """校验外部监听进程是否确实是我们的业务服务（防止按端口误杀其他程序）。"""
    try:
        proc = psutil.Process(pid)
        name = (proc.name() or "").lower()
        cmdline = " ".join(proc.cmdline()).lower()
    except psutil.Error as e:
        return False, f"进程 {pid} 无法检查：{e}"
    if key == "spring-boot":
        if "java" not in name:
            return False, f"pid={pid} name={proc.name()} cmdline={cmdline[:160]}"
        # mvn spring-boot:run / java -jar / IDE 与 argfile 启动的命令行特征
        explicit = ("code-defect-server" in cmdline
                    or "code_defect_server" in cmdline
                    or "spring-boot:run" in cmdline)
        if explicit:
            return True, f"pid={pid} name={proc.name()} cmdline={cmdline[:160]}"
        # Spring Boot 3 fork 进程常用 @argfile，命令行只剩主类 com.codedefect.server.*：
        # 主类包名 + 工作目录锚定到本项目 server 目录，双重确认后才接管
        if "com.codedefect.server" in cmdline:
            try:
                cwd = Path(proc.cwd()).resolve()
                server_dir = SERVER_DIR.resolve()
                if cwd == server_dir or server_dir in cwd.parents:
                    return True, (f"pid={pid} name={proc.name()} cwd={cwd} "
                                  f"cmdline={cmdline[:160]}")
            except psutil.Error:
                pass
        return False, f"pid={pid} name={proc.name()} cmdline={cmdline[:160]}"
    if key == "fast-api":
        if "python" not in name:
            return False, f"pid={pid} name={proc.name()} cmdline={cmdline[:160]}"
        # 合法形态一：python -m uvicorn main:app（Manager 自己即用此方式）
        if "uvicorn" in cmdline and "main:app" in cmdline:
            return True, f"pid={pid} name={proc.name()} cmdline={cmdline[:160]}"
        # 合法形态二：python main.py（start-dev.ps1 / 手工常用，main.py 内部 uvicorn.run）
        # 仅认引擎目录下的 main.py，避免误杀其他同名程序
        try:
            args = proc.cmdline()
            cwd = Path(proc.cwd()).resolve()
            engine_dir = ENGINE_DIR.resolve()
            script = next((a for a in args[1:] if a.lower().endswith("main.py")), None)
            if script:
                script_path = Path(script)
                if not script_path.is_absolute():
                    script_path = cwd / script_path
                script_path = script_path.resolve()
                if script_path == engine_dir / "main.py" or cwd == engine_dir:
                    return True, (f"pid={pid} name={proc.name()} cwd={cwd} "
                                  f"cmdline={cmdline[:160]}")
        except psutil.Error:
            pass
        return False, f"pid={pid} name={proc.name()} cmdline={cmdline[:160]}（非引擎 main.py / uvicorn main:app）"
    return False, "未知服务类型"


def _send_ctrl_c_via_console(root_pid: int) -> bool:
    """附加到 Manager 自建的【隐藏专用控制台】并向其中所有进程注入 CTRL_C。

    效果等价于在服务终端按 Ctrl+C：JVM 触发 ShutdownHook（Spring 优雅关闭）、
    uvicorn 触发 SIGINT 生命周期关闭。仅对 Manager 自己 spawn 的进程使用——
    外部进程可能与用户终端共用控制台，注入会误伤，故外部进程不走此路径。
    """
    kernel32 = ctypes.windll.kernel32
    kernel32.FreeConsole()  # Manager 自身通常无控制台，先解绑无副作用
    if not kernel32.AttachConsole(root_pid):
        return False
    try:
        # 临时屏蔽 Manager 自身的 Ctrl+C 处理，避免注入信号中断本进程
        kernel32.SetConsoleCtrlHandler(None, True)
        # 进程组 0 = 控制台内全部进程（venv 启动器 + 真正监听端口的子解释器都能收到）
        ok = kernel32.GenerateConsoleCtrlEvent(0, 0)
    finally:
        kernel32.SetConsoleCtrlHandler(None, False)
        kernel32.FreeConsole()
    return bool(ok)


def _graceful_signal(key: str, root_pid: int, managed: bool) -> str | None:
    """第一步优雅停止。返回非空字符串表示优雅手段不可用（需直接强杀）。"""
    try:
        proc = psutil.Process(root_pid)
    except psutil.NoSuchProcess:
        return None
    if os.name == "nt":
        # 托管进程：隐藏控制台 + Ctrl+C 注入，真正的优雅停止
        if managed:
            if _send_ctrl_c_via_console(root_pid):
                return None
            # 注入失败（理论上仅当控制台已不存在）：立即回退 terminate，不空耗宽限期
            try:
                proc.terminate()
                return None
            except psutil.Error as e:
                return f"Ctrl+C 注入失败且 terminate 失败({e})"
        # 外部进程不注入控制台（避免误伤与其共用终端的用户 shell）；
        # psutil.terminate() 在 Windows 等同 TerminateProcess，是对外部进程
        # 最温和的可控手段
        try:
            proc.terminate()
            return None
        except psutil.Error as e:
            return f"terminate 失败({e})"
    try:
        # POSIX：先子进程后根进程发 SIGTERM
        for child in proc.children(recursive=True):
            try:
                child.terminate()
            except psutil.Error:
                pass
        proc.terminate()
        return None
    except psutil.Error as e:
        return f"SIGTERM 发送失败({e})"


def _force_kill_tree(root_pid: int) -> None:
    """宽限期结束后的强制手段：递归终止全部子孙进程，再杀根进程。"""
    try:
        parent = psutil.Process(root_pid)
    except psutil.NoSuchProcess:
        return
    children = parent.children(recursive=True)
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


# ============================================================================
# 启动 / 停止核心流程（在后台工作线程中被串行调用）
# ============================================================================

def _start_one(key: str, op: Operation) -> bool:
    spec = SERVICES[key]
    name, port = spec["name"], spec["port"]

    # 幂等：已健康运行则跳过，绝不在同端口重复拉起第二个进程
    listener = _listener_pid(port)
    if listener is not None:
        state, detail, url = _check_health(key)
        if state == "UP":
            with _state_lock:
                rt = _runtimes[key]
                ours = rt.managed_pid and listener in ([rt.managed_pid] + _tree_pids(rt.managed_pid))
                rt.status = RUNNING
                rt.listener_pid = listener
                rt.managed = bool(ours)
                rt.health = "UP"
                rt.health_url = url
                rt.last_error = None
                try:
                    rt.started_at = psutil.Process(listener).create_time()
                except psutil.Error:
                    pass
            owner = "Manager" if ours else "外部启动"
            _append_log(op, f"✓ {name} ({port}) 已在运行（PID={listener}，{owner}），跳过启动")
            return True
        _append_log(op, f"✗ {port} 端口已被 PID={listener} 占用但健康检查未通过（{detail}），"
                        f"为避免重复启动/误杀，本次启动中止；请先停止或排查该进程")
        _set_status(key, FAILED, last_error=f"端口被占用且服务不健康：{detail}")
        return False

    if key == "spring-boot":
        cmd, cwd, extra = _spring_boot_command(), SERVER_DIR, None
    else:
        cmd, cwd = _fastapi_command(), ENGINE_DIR
        token = _read_engine_token()
        extra = {"ENGINE_INTERNAL_TOKEN": token} if token else None

    log_path = _prepare_log_file(key)
    _append_log(op, f"→ 正在启动 {name}（端口 {port}），子进程日志：{log_path.name}")
    try:
        popen = _popen_detached(cmd, cwd, extra, log_path=log_path)
    except Exception as exc:  # noqa: BLE001 —— 启动失败要如实反馈
        _append_log(op, f"✗ {name} 进程创建失败：{exc}")
        _set_status(key, FAILED, last_error=str(exc))
        return False

    with _state_lock:
        rt = _runtimes[key]
        rt.popen = popen
        rt.managed_pid = popen.pid
        rt.managed = True
        rt.started_at = time.time()
        rt.health = "UNCHECKED"
        rt.health_url = None
        rt.last_error = None
        rt.op_id = op.id
    _set_status(key, STARTING)

    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS

    # 阶段一：等待端口监听；同时发现“进程启动即退出”（典型：端口被占用 / 配置缺失）
    port_ready = False
    while time.monotonic() < deadline:
        if popen.poll() is not None:
            msg = (f"{name} 进程启动后立即退出（exit={popen.returncode}），"
                   f"常见原因为端口 {port} 被占用或配置缺失，请查看日志：{log_path.name}")
            _append_log(op, f"✗ {msg}")
            _set_status(key, FAILED, last_error=msg)
            return False
        if _listener_pid(port) is not None:
            port_ready = True
            break
        time.sleep(POLL_INTERVAL)

    if not port_ready:
        msg = f"{name} 在 {STARTUP_TIMEOUT_SECONDS}s 内未监听端口 {port}，请查看日志：{log_path.name}"
        _append_log(op, f"✗ {msg}")
        _set_status(key, FAILED, last_error=msg)
        return False

    _append_log(op, f"→ {name} 端口 {port} 已监听，开始健康检查 ...")
    _set_status(key, HEALTH_CHECKING)
    _health_cache.pop(key, None)

    # 阶段二：健康检查通过才是真正 RUNNING
    while time.monotonic() < deadline:
        if popen.poll() is not None:
            msg = f"{name} 在健康检查阶段退出（exit={popen.returncode}），请查看日志：{log_path.name}"
            _append_log(op, f"✗ {msg}")
            _set_status(key, FAILED, last_error=msg)
            return False
        state, detail, url = _check_health(key)
        if state == "UP":
            _set_status(key, RUNNING, health="UP", health_url=url, last_error=None)
            _append_log(op, f"✓ {name} 启动成功，健康检查通过（{url}），端口 {port} 就绪")
            return True
        time.sleep(POLL_INTERVAL)

    msg = f"{name} 端口已就绪但健康检查在 {STARTUP_TIMEOUT_SECONDS}s 内未通过，请查看日志：{log_path.name}"
    _append_log(op, f"✗ {msg}")
    _set_status(key, FAILED, health="DOWN", last_error=msg)
    return False


def _resolve_stop_target(key: str, op: Operation) -> tuple[int | None, bool, str | None]:
    """确定要停止的根 PID 与是否 Manager 托管。

    优先使用自有台账；外部监听进程必须通过身份校验，否则拒绝停止。
    返回 (pid, managed, refuse_reason)。
    """
    with _state_lock:
        rt = _runtimes[key]
        managed_pid = rt.managed_pid
        popen = rt.popen

    if managed_pid is not None and popen is not None and popen.poll() is None:
        return managed_pid, True, None
    if managed_pid is not None and psutil.pid_exists(managed_pid):
        return managed_pid, True, None

    listener = _listener_pid(SERVICES[key]["port"])
    if listener is None:
        return None, False, None

    ok, evidence = _looks_like_service(key, listener)
    if not ok:
        return None, False, (f"端口 {SERVICES[key]['port']} 被非本系统进程占用（{evidence}），"
                             f"为避免误杀其他程序，已拒绝停止；请确认后手动处理")
    _append_log(op, f"→ 端口监听进程（PID={listener}）通过身份校验，按外部托管进程接管停止")
    # 接管为已知进程（managed=False），后续状态仍可追踪
    with _state_lock:
        rt = _runtimes[key]
        rt.managed_pid = listener
        rt.managed = False
    return listener, False, None


def _stop_one(key: str, op: Operation) -> bool:
    spec = SERVICES[key]
    name, port = spec["name"], spec["port"]
    _set_status(key, STOPPING, last_error=None)

    root_pid, managed, refuse = _resolve_stop_target(key, op)
    if refuse:
        _append_log(op, f"✗ {refuse}")
        _set_status(key, FAILED, last_error=refuse)
        return False
    if root_pid is None:
        _append_log(op, f"✓ {name} 未在运行，无需停止")
        with _state_lock:
            rt = _runtimes[key]
            rt.status = STOPPED
            rt.popen = None
            rt.managed_pid = None
            rt.managed = False
            rt.listener_pid = None
            rt.started_at = None
            rt.health = "UNCHECKED"
            rt.last_error = None
        return True

    owner = "Manager 托管进程" if managed else "外部启动进程"
    _append_log(op, f"→ 正在优雅停止 {name}（PID={root_pid}，{owner}），宽限 {GRACEFUL_STOP_SECONDS}s ...")
    fallback = _graceful_signal(key, root_pid, managed)
    if fallback:
        _append_log(op, f"· {fallback}")

    if _wait_port_free(port, GRACEFUL_STOP_SECONDS):
        _append_log(op, f"✓ {name} 已优雅停止，端口 {port} 释放")
    else:
        _append_log(op, f"→ 宽限期结束仍在监听，强制终止进程树（PID={root_pid} 及其子孙进程）...")
        _force_kill_tree(root_pid)
        # Windows + spring-boot:run 场景：Ctrl+C 可能只终止 cmd/mvn 启动器链路，
        # Maven fork 的应用 JVM 被“孤儿化”后不再挂在 root_pid 树下。按停止前
        # 实际监听端口的 PID 精确补杀（托管进程直接信任；外部进程再次身份校验，
        # 仍然绝不按端口误杀其他程序）。
        holder = _listener_pid(port)
        if holder is not None and holder != root_pid:
            safe = managed
            if not safe:
                ok, evidence = _looks_like_service(key, holder)
                safe = ok
                if not ok:
                    _append_log(op, f"✗ 端口仍由 PID={holder} 占用且身份校验未通过（{evidence}），拒绝补杀")
            if safe:
                _append_log(op, f"→ 启动器链路已退出但应用进程仍在（PID={holder}），补杀其进程树 ...")
                _force_kill_tree(holder)
        if _wait_port_free(port, FORCE_STOP_SECONDS):
            _append_log(op, f"✓ {name} 已强制停止，端口 {port} 释放")
        else:
            holder = _listener_pid(port)
            msg = f"{name} 停止后端口 {port} 仍被 PID={holder} 占用，可能存在残留进程"
            _append_log(op, f"✗ {msg}")
            _set_status(key, FAILED, last_error=msg)
            return False

    with _state_lock:
        rt = _runtimes[key]
        rt.status = STOPPED
        rt.popen = None
        rt.managed_pid = None
        rt.managed = False
        rt.listener_pid = None
        rt.started_at = None
        rt.health = "UNCHECKED"
        rt.last_error = None
    _health_cache.pop(key, None)
    return True


def _run_operation(op: Operation, actions: list[tuple[str, str]]) -> None:
    """在串行锁内按序执行 (动作, 服务键)；动作必须全部成功才算成功。"""
    try:
        with _exec_lock:
            results = {}
            for action, key in actions:
                if action == "start":
                    results[f"start:{key}"] = _start_one(key, op)
                else:
                    results[f"stop:{key}"] = _stop_one(key, op)
                # 重启严格流程：前一步失败立即终止，绝不带错继续
                if not results[f"{action}:{key}"]:
                    break
            ok = all(results.values()) and len(results) == len(actions)
        with _state_lock:
            op.status = "success" if ok else "failed"
            op.success = ok
            op.message = "操作完成" if ok else "部分操作未完成，请查看日志"
            op.updated_at = time.time()
            for _, key in actions:
                if _runtimes[key].op_id == op.id:
                    _runtimes[key].op_id = None
    except Exception as exc:  # noqa: BLE001 —— 任何意外都要反馈给前端，不能让操作卡死在 running
        _append_log(op, f"✗ Manager 执行异常：{exc}")
        with _state_lock:
            op.status = "failed"
            op.success = False
            op.message = f"Manager 执行异常：{exc}"
            op.updated_at = time.time()


def _submit_op(op_type: str, keys: list, actions: list[tuple[str, str]]) -> tuple[str, bool]:
    """提交异步操作。若目标服务已有在途操作，直接复用其 operationId（重复点击去重）。"""
    with _state_lock:
        for key in keys:
            existing_id = _runtimes[key].op_id
            existing = _operations.get(existing_id) if existing_id else None
            if existing and existing.status == "running":
                return existing.id, False
        op = Operation(id=uuid.uuid4().hex, op_type=op_type, targets=list(keys))
        _operations[op.id] = op
        for key in keys:
            _runtimes[key].op_id = op.id
        # 控制内存中的操作记录数量
        if len(_operations) > 60:
            for old_id in sorted(_operations,
                                 key=lambda i: _operations[i].created_at)[:20]:
                _operations.pop(old_id, None)
    thread = threading.Thread(target=_run_operation, args=(op, actions), daemon=True)
    thread.start()
    return op.id, True


# ============================================================================
# 状态快照
# ============================================================================

def _snapshot(key: str) -> dict:
    spec = SERVICES[key]
    port = spec["port"]
    with _state_lock:
        rt = _runtimes[key]
        # 操作占用态（STARTING/HEALTH_CHECKING/STOPPING）具有最高优先级，
        # 被动检测不得覆盖
        if rt.status in BUSY_STATES:
            return {
                "key": key, "status": rt.status, "running": False,
                "port": port, "pid": rt.managed_pid,
                "startedAt": rt.started_at,
                "managed": rt.managed, "health": rt.health,
                "healthUrl": rt.health_url, "lastError": rt.last_error,
                "operationId": rt.op_id,
            }
        last_status = rt.status
        last_error = rt.last_error

    listener = _listener_pid(port)
    if listener is None:
        # 进程与端口都没了：如实反映为 STOPPED（此前 FAILED 的细节保留在操作日志中）
        with _state_lock:
            if rt.status != STOPPED:
                rt.status = STOPPED
            rt.listener_pid = None
            rt.health = "UNCHECKED"
        return {
            "key": key, "status": STOPPED, "running": False,
            "port": port, "pid": None, "startedAt": None,
            "managed": False, "health": "UNCHECKED",
            "healthUrl": None, "lastError": last_error if last_status == FAILED else None,
            "operationId": None,
        }

    state, detail, url = _check_health(key, use_cache=True)
    if state == "UP":
        # 判断监听者是否属于 Manager 托管的进程树
        with _state_lock:
            managed_root = rt.managed_pid
        managed = False
        if managed_root:
            try:
                tree = {managed_root} | set(_tree_pids(managed_root))
                managed = listener in tree
            except psutil.Error:
                managed = False
        try:
            started_at = psutil.Process(listener).create_time()
        except psutil.Error:
            started_at = None
        with _state_lock:
            rt.status = RUNNING
            rt.listener_pid = listener
            rt.managed = managed
            rt.started_at = started_at
            rt.health = "UP"
            rt.health_url = url
            rt.last_error = None
        return {
            "key": key, "status": RUNNING, "running": True,
            "port": port, "pid": listener, "startedAt": started_at,
            "managed": managed, "health": "UP", "healthUrl": url,
            "lastError": None, "operationId": None,
        }

    # 端口在听但健康检查未通过：不确定状态（不武断报 FAILED，也不冒充 RUNNING）
    with _state_lock:
        rt.status = UNKNOWN
        rt.listener_pid = listener
        rt.health = "DOWN"
        rt.last_error = detail
    return {
        "key": key, "status": UNKNOWN, "running": False,
        "port": port, "pid": listener, "startedAt": None,
        "managed": False, "health": "DOWN",
        "healthUrl": None, "lastError": detail,
        "operationId": None,
    }


# ============================================================================
# HTTP 接口
# ============================================================================

def _ok(data, message: str = "ok") -> dict:
    return {"code": 200, "message": message, "data": data}


def _fail(message: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"code": code, "message": message, "data": None}, status_code=200)


@app.get("/health")
def health():
    return _ok({"service": "manager", "port": RUNTIME_PORT})


@app.get("/status")
def status():
    # 两个服务的健康检查并行执行，压缩 /status 响应时间
    with ThreadPoolExecutor(max_workers=len(SERVICES)) as pool:
        snapshots = list(pool.map(_snapshot, SERVICES))
    data = {s["key"]: s for s in snapshots}
    # 兼容驼峰别名
    data["springBoot"] = data["spring-boot"]
    data["fastApi"] = data["fast-api"]
    return _ok(data)


def _op_payload(op: Operation) -> dict:
    with _state_lock:
        return {
            "operationId": op.id,
            "type": op.op_type,
            "targets": list(op.targets),
            "status": op.status,
            "success": op.success,
            "message": op.message,
            "logs": list(op.logs),
            "logCount": op.log_count,
            "createdAt": op.created_at,
            "updatedAt": op.updated_at,
        }


@app.get("/operations/{op_id}")
def get_operation(op_id: str):
    with _state_lock:
        op = _operations.get(op_id)
        if op is None:
            return _fail("操作不存在或已过期", 404)
        return _ok(_op_payload(op))


@app.post("/start")
def start_all():
    actions = [("start", k) for k in SERVICE_ORDER]
    op_id, created = _submit_op("start", SERVICE_ORDER, actions)
    return _ok({"operationId": op_id, "deduplicated": not created}, "启动任务已提交")


@app.post("/stop")
def stop_all():
    # 停止顺序：先引擎后后端也可；保持与定义一致顺序，互不影响
    actions = [("stop", k) for k in SERVICE_ORDER]
    op_id, created = _submit_op("stop", SERVICE_ORDER, actions)
    return _ok({"operationId": op_id, "deduplicated": not created}, "停止任务已提交")


@app.post("/restart")
def restart_all():
    # 严格：每个服务 stop → 确认停止 → start → 健康检查；按后端→引擎顺序
    actions: list[tuple[str, str]] = []
    for k in SERVICE_ORDER:
        actions.append(("stop", k))
        actions.append(("start", k))
    op_id, created = _submit_op("restart", SERVICE_ORDER, actions)
    return _ok({"operationId": op_id, "deduplicated": not created}, "重启任务已提交")


@app.post("/start/{key}")
def start_one(key: str):
    if key not in SERVICES:
        return _fail(f"未知服务: {key}")
    op_id, created = _submit_op("start", [key], [("start", key)])
    return _ok({"operationId": op_id, "deduplicated": not created}, "启动任务已提交")


@app.post("/stop/{key}")
def stop_one(key: str):
    if key not in SERVICES:
        return _fail(f"未知服务: {key}")
    op_id, created = _submit_op("stop", [key], [("stop", key)])
    return _ok({"operationId": op_id, "deduplicated": not created}, "停止任务已提交")


@app.post("/restart/{key}")
def restart_one(key: str):
    if key not in SERVICES:
        return _fail(f"未知服务: {key}")
    op_id, created = _submit_op("restart", [key], [("stop", key), ("start", key)])
    return _ok({"operationId": op_id, "deduplicated": not created}, "重启任务已提交")


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return JSONResponse(
        {"code": 500, "message": f"Manager 内部错误: {exc}", "data": None},
        status_code=500,
    )


# ============================================================================
# 端口避让 + 运行时发现文件
# ============================================================================

def _can_bind(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _write_runtime_file(port: int) -> None:
    payload = {
        "host": HOST,
        "port": port,
        "pid": os.getpid(),
        "startedAt": time.time(),
    }
    tmp = RUNTIME_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, RUNTIME_FILE)


def _remove_runtime_file(port: int) -> None:
    try:
        current = json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
        # 仅当文件仍指向本实例时才删除，避免误删新实例的发现文件
        if current.get("pid") == os.getpid() and current.get("port") == port:
            RUNTIME_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _run_with_port_fallback():
    global RUNTIME_PORT
    # 若运行时文件指向一个已死亡的旧实例，先清理
    try:
        if RUNTIME_FILE.exists():
            old = json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
            if not psutil.pid_exists(int(old.get("pid", -1))):
                RUNTIME_FILE.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass

    chosen = None
    for offset in range(MAX_PORT_TRIES):
        candidate = DEFAULT_PORT + offset
        if _can_bind(HOST, candidate):
            chosen = candidate
            break
        print(f"[manager] 端口 {candidate} 被占用，尝试下一个 ...", flush=True)
    if chosen is None:
        raise RuntimeError(f"端口 {DEFAULT_PORT}~{DEFAULT_PORT + MAX_PORT_TRIES - 1} 均不可用")

    _write_runtime_file(chosen)
    RUNTIME_PORT = chosen
    atexit.register(_remove_runtime_file, chosen)

    config = uvicorn.Config(app, host=HOST, port=chosen, log_level="warning")
    server = uvicorn.Server(config)
    # 预绑定 socket 交给 uvicorn，确保实际监听端口与发现文件一致
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((HOST, chosen))
    sock.setblocking(False)

    print(f"[manager] 服务控制台 Manager 启动于 http://{HOST}:{chosen}"
          f"{'（默认 8123 被占用，已自动顺延）' if chosen != DEFAULT_PORT else ''}", flush=True)
    print(f"[manager] Spring Boot 目录: {SERVER_DIR}", flush=True)
    print(f"[manager] FastAPI    目录: {ENGINE_DIR}（解释器: {ENGINE_PYTHON}）", flush=True)
    print(f"[manager] 运行时发现文件: {RUNTIME_FILE}", flush=True)

    import asyncio
    try:
        asyncio.run(server.serve(sockets=[sock]))
    finally:
        _remove_runtime_file(chosen)
        sock.close()


RUNTIME_PORT = DEFAULT_PORT

if __name__ == "__main__":
    _run_with_port_fallback()
