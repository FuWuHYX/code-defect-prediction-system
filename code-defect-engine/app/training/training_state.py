"""训练任务状态持久化（纯文件存储，不写数据库）。

产物：
    results/training_tasks/<task_id>.json   每个任务一份完整状态
    results/training_state.json             最近一次任务摘要（方便人看）

状态机：RUNNING → SUCCESS / FAILED / PAUSED
    - RUNNING  任务已启动（脚本进程存活期间）
    - SUCCESS  正常结束
    - FAILED   非零退出 / 异常
    - PAUSED   Ctrl+C / 中断（checkpoint_interrupt.pt 已尽力保存）

只由统一入口 scripts/train.py 写入；直接运行旧脚本不产生状态文件
（保持旧行为）。查询走只读 API：GET /api/engine/training/tasks。
"""

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.core.config import BASE_DIR
from app.core.logger import get_logger

logger = get_logger(__name__)

TASKS_DIR = Path(os.getenv(
    "TRAINING_TASKS_DIR", str(BASE_DIR / "results" / "training_tasks")
))
LATEST_STATE_PATH = Path(os.getenv(
    "TRAINING_STATE_PATH", str(BASE_DIR / "results" / "training_state.json")
))

STATUS_RUNNING = "RUNNING"
STATUS_PAUSED = "PAUSED"
STATUS_FAILED = "FAILED"
STATUS_SUCCESS = "SUCCESS"
VALID_STATUSES = {STATUS_RUNNING, STATUS_PAUSED, STATUS_FAILED, STATUS_SUCCESS}

_TASK_ID_RE = __import__("re").compile(r"^[A-Za-z0-9_\-]{1,80}$")


class TrainingStateError(RuntimeError):
    """任务状态文件缺失 / 非法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _task_path(task_id: str) -> Path:
    if not _TASK_ID_RE.fullmatch(task_id):
        raise TrainingStateError(f"task_id 非法：{task_id!r}")
    return TASKS_DIR / f"{task_id}.json"


def _dump(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


def _load(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("training task file unreadable: %s (%s)", path, e)
        return None


def create_task(
    model_type: str,
    *,
    mode: str,
    dataset_version: str = "",
    checkpoint: str = "",
    command: str = "",
) -> dict:
    """创建 RUNNING 任务；task_id = {model_type}_{时间戳}_{短随机}。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    task_id = f"{model_type}_{ts}_{uuid.uuid4().hex[:6]}"
    task = {
        "task_id": task_id,
        "model_type": model_type,
        "mode": mode,
        "dataset_version": dataset_version,
        "checkpoint": checkpoint,
        "epoch": None,
        "step": None,
        "status": STATUS_RUNNING,
        "started_at": _now(),
        "updated_at": _now(),
        "error": "",
        "pid": os.getpid(),
        "command": command,
    }
    _dump(_task_path(task_id), task)
    _dump(LATEST_STATE_PATH, task)
    logger.info("training task created: %s (%s/%s)", task_id, mode, model_type)
    return task


def update_task(task_id: str, **fields) -> dict:
    """更新任务字段（status / checkpoint / epoch / step / error）。"""
    path = _task_path(task_id)
    task = _load(path)
    if task is None:
        raise TrainingStateError(f"任务不存在：{task_id}")

    status = fields.get("status")
    if status is not None:
        if status not in VALID_STATUSES:
            raise TrainingStateError(f"非法状态：{status}")
        task["status"] = status
    for key in ("checkpoint", "epoch", "step", "error", "dataset_version"):
        if fields.get(key) is not None:
            task[key] = fields[key]
    task["updated_at"] = _now()
    _dump(path, task)
    _dump(LATEST_STATE_PATH, task)
    return task


def get_task(task_id: str) -> Optional[dict]:
    path = _task_path(task_id)
    return _load(path)


def list_tasks() -> List[dict]:
    """全部任务（按 started_at 倒序）；目录缺失返回空列表。"""
    if not TASKS_DIR.exists():
        return []
    tasks = []
    for f in sorted(TASKS_DIR.glob("*.json")):
        task = _load(f)
        if task:
            tasks.append(task)
    tasks.sort(key=lambda t: t.get("started_at", ""), reverse=True)
    return tasks
