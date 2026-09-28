"""训练任务只读查询接口（本阶段不做网页在线启动训练）。

    GET /api/engine/training/tasks          全部任务（倒序）
    GET /api/engine/training/tasks/{id}     单个任务详情

数据源为 results/training_tasks/*.json（由 scripts/train.py 写入），
本接口只读，不提供任何启动 / 删除操作。
"""

from fastapi import APIRouter, HTTPException

from app.training.training_state import TrainingStateError, get_task, list_tasks

router = APIRouter()


@router.get("/tasks")
def list_training_tasks():
    tasks = list_tasks()
    return {"total": len(tasks), "tasks": tasks}


@router.get("/tasks/{task_id}")
def get_training_task(task_id: str):
    try:
        task = get_task(task_id)
    except TrainingStateError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if task is None:
        raise HTTPException(status_code=404, detail=f"训练任务不存在：{task_id}")
    return task
