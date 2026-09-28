"""训练任务状态子包（本阶段新增；只做状态记录与查询，不负责启动训练）。

训练仍由脚本启动（scripts/train.py → 现有 trainer/脚本），
本包只负责把任务状态落盘为 results/training_tasks/*.json，
并供只读查询接口 GET /api/engine/training/tasks 使用。
"""

from app.training.training_state import (
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    TrainingStateError,
    create_task,
    get_task,
    list_tasks,
    update_task,
)

__all__ = [
    "STATUS_FAILED",
    "STATUS_PAUSED",
    "STATUS_RUNNING",
    "STATUS_SUCCESS",
    "TrainingStateError",
    "create_task",
    "get_task",
    "list_tasks",
    "update_task",
]
