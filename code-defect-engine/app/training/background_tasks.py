"""引擎 Web 触发的后台长任务存储（内存 + JSON 落盘）。

供 Final Fusion 训练（任务 8）与 SZZ 标注（任务 4）等 Web 化长任务复用：

- 内存字典提供轮询实时性；每个任务同时落盘
  ``results/background_tasks/<task_id>.json``，引擎重启后历史任务仍可查询；
- 每个 kind 独立单线程串行执行（训练类任务存在版本号 / 文件竞争，禁止并发）；
- 引擎重启时将上次未完成（PENDING/RUNNING）的任务置为 FAILED，
  避免前端永远轮询不到终态。

任务状态机：PENDING → RUNNING → SUCCESS / FAILED。
"""

import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.core.config import BASE_DIR
from app.core.logger import get_logger

logger = get_logger(__name__)

TASKS_DIR = Path(os.getenv(
    "BACKGROUND_TASKS_DIR", str(BASE_DIR / "results" / "background_tasks")
))

STATUS_PENDING = "PENDING"
STATUS_RUNNING = "RUNNING"
STATUS_SUCCESS = "SUCCESS"
STATUS_FAILED = "FAILED"
ACTIVE_STATUSES = (STATUS_PENDING, STATUS_RUNNING)

STEP_PENDING = "pending"
STEP_RUNNING = "running"
STEP_DONE = "done"

# 终态任务文件默认保留天数（results/background_tasks 只增不减问题）
DEFAULT_RETENTION_DAYS = 7
_TMP_RETENTION_SECONDS = 24 * 3600

# RUNNING 任务超过该秒数无任何进度更新 → 视为线程挂起，查询时自动置 FAILED
# （进程崩溃场景由 _recover_interrupted 在重启时处理；这里覆盖「进程存活但
# 工作线程卡死」导致前端无限轮询的场景。<=0 表示关闭该检测）
RUNNING_STALE_SECONDS = int(os.getenv("BACKGROUND_TASK_RUNNING_STALE_SECONDS", "7200"))


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _seconds_since(ts) -> Optional[float]:
    try:
        dt = datetime.strptime(str(ts), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None
    return (datetime.now() - dt).total_seconds()


def new_task_id(kind: str) -> str:
    """task_id = {kind}_{yyyyMMdd_HHMMSS}_{6位hex}，仅含字母数字下划线。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{kind}_{ts}_{uuid.uuid4().hex[:6]}"


class BackgroundTaskStore:
    """单一 kind 的后台任务存储 + 串行执行器。"""

    def __init__(self, kind: str, *, tasks_dir: Path = TASKS_DIR,
                 max_workers: int = 1,
                 retention_days: int = DEFAULT_RETENTION_DAYS):
        self.kind = kind
        self.tasks_dir = Path(tasks_dir)
        self.retention_days = max(1, int(retention_days))
        self._tasks: Dict[str, dict] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix=f"bg-{kind}"
        )
        self._recover_interrupted()
        self.purge_expired()

    # ---------------------------------------------------------------
    # 持久化
    # ---------------------------------------------------------------

    def _path(self, task_id: str) -> Path:
        return self.tasks_dir / f"{task_id}.json"

    def _dump(self, task: dict) -> None:
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._path(task["task_id"]).with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(task, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path(task["task_id"]))

    def _load_file(self, task_id: str) -> Optional[dict]:
        path = self._path(task_id)
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("background task file unreadable: %s (%s)", path, e)
            return None

    def _recover_interrupted(self) -> None:
        """进程重启后，将本 kind 未完成任务标记为 FAILED。"""
        if not self.tasks_dir.exists():
            return
        for path in self.tasks_dir.glob(f"{self.kind}_*.json"):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    task = json.load(fh)
            except (json.JSONDecodeError, OSError):
                continue
            if task.get("status") in ACTIVE_STATUSES:
                task["status"] = STATUS_FAILED
                task["error"] = "引擎进程重启，任务中断，请重新发起"
                task["updated_at"] = _now()
                task["finished_at"] = task["updated_at"]
                self._dump(task)
                logger.info("recovered interrupted background task: %s",
                            task.get("task_id"))

    def purge_expired(self) -> int:
        """删除超过保留期的终态任务文件与陈旧 .tmp，返回删除文件数。

        仅清理 SUCCESS / FAILED 任务；活动任务永不删除，避免丢进度。
        """
        removed = 0
        if not self.tasks_dir.exists():
            return 0
        cutoff = datetime.now() - timedelta(days=self.retention_days)
        for path in self.tasks_dir.glob(f"{self.kind}_*.json"):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    task = json.load(fh)
            except (json.JSONDecodeError, OSError):
                continue
            if task.get("status") in ACTIVE_STATUSES:
                continue
            finished = task.get("finished_at")
            finished_dt = None
            if finished:
                try:
                    finished_dt = datetime.strptime(finished, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    finished_dt = None
            # finished_at 异常时退回文件修改时间
            if finished_dt is None:
                finished_dt = datetime.fromtimestamp(path.stat().st_mtime)
            if finished_dt < cutoff:
                try:
                    path.unlink()
                    removed += 1
                    self._tasks.pop(path.name[:-5], None)
                except OSError:
                    pass
        # 残留临时文件（崩溃写入中断）按 mtime 清理
        now = time.time()
        for tmp in self.tasks_dir.glob("*.tmp"):
            try:
                if now - tmp.stat().st_mtime > _TMP_RETENTION_SECONDS:
                    tmp.unlink()
                    removed += 1
            except OSError:
                pass
        if removed:
            logger.info("purged %s expired background task file(s) under %s",
                        removed, self.tasks_dir)
        return removed

    # ---------------------------------------------------------------
    # 读写
    # ---------------------------------------------------------------

    def create(self, *, steps: Optional[List[dict]] = None,
               stats: Optional[dict] = None) -> dict:
        task_id = new_task_id(self.kind)
        now = _now()
        task = {
            "task_id": task_id,
            "kind": self.kind,
            "status": STATUS_PENDING,
            "stage": None,
            "percent": 0,
            "message": "任务已创建，等待执行",
            "steps": [dict(s, status=STEP_PENDING) for s in (steps or [])],
            "stats": stats or {},
            "result": None,
            "error": "",
            "started_at": now,
            "updated_at": now,
            "finished_at": None,
            "pid": os.getpid(),
        }
        with self._lock:
            self._tasks[task_id] = task
            self._dump(task)
        logger.info("background task created: %s (kind=%s)", task_id, self.kind)
        return task

    def get(self, task_id: str) -> Optional[dict]:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            task = self._load_file(task_id)
            if task is not None and task.get("kind") == self.kind:
                with self._lock:
                    self._tasks[task_id] = task
        if task is not None:
            task = self._fail_if_stale(task_id, task)
        return task

    def _fail_if_stale(self, task_id: str, task: dict) -> dict:
        """活动任务长时间无进度更新 → 判定线程挂起，查询时置 FAILED。

        覆盖「进程存活但工作线程卡死」场景（进程崩溃已由 _recover_interrupted
        在重启时处理）。PENDING 同样检测：单执行器被卡死任务阻塞时，排队任务
        会永久停在 PENDING，同样需要超时兜底，否则前端无限轮询。
        """
        if RUNNING_STALE_SECONDS <= 0 or task.get("status") not in ACTIVE_STATUSES:
            return task
        elapsed = _seconds_since(task.get("updated_at"))
        if elapsed is None or elapsed <= RUNNING_STALE_SECONDS:
            return task
        with self._lock:
            current = self._tasks.get(task_id, task)
            # 双重检查：并发下可能已被执行线程推进到终态
            if current.get("status") not in ACTIVE_STATUSES:
                return dict(current)
            current["status"] = STATUS_FAILED
            current["error"] = (
                f"任务超过 {RUNNING_STALE_SECONDS} 秒无进度更新，判定为中断，请重新发起"
            )
            current["message"] = "任务执行超时中断"
            current["updated_at"] = _now()
            current["finished_at"] = current["updated_at"]
            self._dump(current)
            logger.warning("background task marked stale-failed: %s (kind=%s)",
                           task_id, self.kind)
            return dict(current)

    def list(self, limit: Optional[int] = 20) -> List[dict]:
        ids = set(self._tasks.keys())
        if self.tasks_dir.exists():
            ids.update(
                p.name[:-5] for p in self.tasks_dir.glob(f"{self.kind}_*.json")
            )
        tasks = [t for t in (self.get(i) for i in ids) if t is not None]
        tasks.sort(key=lambda t: t.get("started_at", ""), reverse=True)
        # limit 为 None 表示全量返回（防重入判定必须覆盖全部任务，不能截断）
        return tasks if limit is None else tasks[:limit]

    def find_active_id(self) -> Optional[str]:
        # 全量扫描：任务积压超过任意固定条数时，截断会漏判活动任务导致防重入失效
        for task in self.list(limit=None):
            if task.get("status") in ACTIVE_STATUSES:
                return task["task_id"]
        return None

    def update(self, task_id: str, *, status: Optional[str] = None,
               stage: Optional[str] = None, percent: Optional[int] = None,
               message: Optional[str] = None, stats: Optional[dict] = None,
               result: Optional[dict] = None, error: Optional[str] = None,
               extra: Optional[dict] = None) -> dict:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise KeyError(f"background task not found: {task_id}")

            if status is not None:
                task["status"] = status
            if percent is not None:
                task["percent"] = max(0, min(100, int(percent)))
            if message is not None:
                task["message"] = message
            if stats is not None:
                task["stats"] = stats
            if result is not None:
                task["result"] = result
            if error is not None:
                task["error"] = error
            if extra:
                task.setdefault("stats", {}).update(extra)

            if stage is not None and stage != task.get("stage"):
                task["stage"] = stage
                self._advance_steps(task, stage)

            task["updated_at"] = _now()
            if status in (STATUS_SUCCESS, STATUS_FAILED):
                task["finished_at"] = task["updated_at"]
                task["percent"] = 100 if status == STATUS_SUCCESS else task["percent"]
            self._dump(task)
            return dict(task)

    @staticmethod
    def _advance_steps(task: dict, stage: str) -> None:
        """进入新阶段：之前的步骤置 done，当前步骤置 running。"""
        reached = False
        for step in task.get("steps", []):
            if step["key"] == stage:
                step["status"] = STEP_RUNNING
                reached = True
            elif not reached and step["status"] != STEP_DONE:
                step["status"] = STEP_DONE
        # 未在 steps 中声明的阶段（防御性）不影响进度
        if not reached:
            return
        # 当前阶段之后的步骤保持 pending；之前未闭合的 running 置 done
        for step in task["steps"]:
            if step["key"] == stage:
                break
            if step["status"] == STEP_RUNNING:
                step["status"] = STEP_DONE

    # ---------------------------------------------------------------
    # 执行
    # ---------------------------------------------------------------

    def submit(self, task_id: str, fn: Callable[[Callable], None]) -> None:
        """提交任务；fn 接收一个 progress 回调：

            progress(stage: str, percent: int, message: str = "")
        """
        def progress(stage: str, percent: int, message: str = "") -> None:
            self.update(task_id, stage=stage, percent=percent, message=message)

        def wrapper() -> None:
            self.update(task_id, status=STATUS_RUNNING,
                        message="任务开始执行")
            try:
                fn(progress)
            except Exception as e:  # noqa: BLE001 - 线程内全部异常落任务状态
                logger.exception("background task failed: %s", task_id)
                self.update(task_id, status=STATUS_FAILED,
                            error=str(e), message="任务执行失败")
                return
            # 全部步骤收尾为 done
            with self._lock:
                task = self._tasks.get(task_id)
                if task is not None:
                    for step in task.get("steps", []):
                        step["status"] = STEP_DONE
            self.update(task_id, status=STATUS_SUCCESS, percent=100,
                        message="任务完成")

        self._executor.submit(wrapper)
