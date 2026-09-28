"""训练任务状态持久化测试（纯文件 + 只读 API，无 DB）。

覆盖（规格二十一 / 二十二）：
    - create_task：RUNNING 初始状态 + 任务文件 + latest 摘要同步
    - update_task：状态机字段更新 / 非法状态拒绝 / 不存在任务拒绝
    - task_id 白名单（防路径穿越）
    - list_tasks：倒序聚合
    - GET /api/.../training/tasks 只读接口 200 / 404 / 400
"""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.training_api import router as training_router
from app.training import training_state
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


@pytest.fixture
def state_paths(tmp_path, monkeypatch):
    """把状态文件重定向到临时目录，避免污染真实 results/。"""
    tasks_dir = tmp_path / "training_tasks"
    latest = tmp_path / "training_state.json"
    monkeypatch.setattr(training_state, "TASKS_DIR", tasks_dir)
    monkeypatch.setattr(training_state, "LATEST_STATE_PATH", latest)
    return tasks_dir, latest


# ---------------------------------------------------------------
# 状态机
# ---------------------------------------------------------------

def test_create_task_running_with_files(state_paths):
    tasks_dir, latest = state_paths
    task = create_task(
        "codebert-finetune", mode="full", dataset_version="dataset_v002",
        checkpoint="", command="python scripts/train.py --mode full",
    )
    assert task["status"] == STATUS_RUNNING
    assert task["epoch"] is None and task["step"] is None
    assert task["task_id"].startswith("codebert-finetune_")

    task_file = tasks_dir / f"{task['task_id']}.json"
    assert task_file.exists()
    latest_task = json.loads(latest.read_text(encoding="utf-8"))
    assert latest_task["task_id"] == task["task_id"]
    assert latest_task["mode"] == "full"


def test_update_task_lifecycle(state_paths):
    _, latest = state_paths
    task = create_task("xgboost", mode="incremental",
                       dataset_version="dataset_v003")

    updated = update_task(
        task["task_id"], status=STATUS_SUCCESS, epoch=3, step=12,
        checkpoint="checkpoints/codebert_x/run/checkpoint_last.pt",
    )
    assert updated["status"] == STATUS_SUCCESS
    assert updated["epoch"] == 3 and updated["step"] == 12
    assert updated["updated_at"] >= updated["started_at"]

    fetched = get_task(task["task_id"])
    assert fetched["status"] == STATUS_SUCCESS
    assert json.loads(latest.read_text(encoding="utf-8"))["epoch"] == 3


def test_update_task_paused_and_failed_states(state_paths):
    task = create_task("codebert-finetune", mode="resume")
    assert update_task(task["task_id"], status=STATUS_PAUSED,
                       error="KeyboardInterrupt")["status"] == STATUS_PAUSED
    task2 = create_task("xgboost", mode="full")
    assert update_task(task2["task_id"], status=STATUS_FAILED,
                       error="exit code 1")["status"] == STATUS_FAILED


def test_update_task_invalid_status_rejected(state_paths):
    task = create_task("xgboost", mode="full")
    with pytest.raises(TrainingStateError, match="非法状态"):
        update_task(task["task_id"], status="STOPPED")
    # 状态被拒绝后原状态不变
    assert get_task(task["task_id"])["status"] == STATUS_RUNNING


def test_update_missing_task_rejected(state_paths):
    with pytest.raises(TrainingStateError, match="任务不存在"):
        update_task("xgboost_20990101_000000_abc123", status=STATUS_SUCCESS)


@pytest.mark.parametrize("bad_id", ["../evil", "a b", "", "x" * 81, "a/b"])
def test_invalid_task_id_rejected(state_paths, bad_id):
    with pytest.raises(TrainingStateError, match="task_id 非法"):
        get_task(bad_id)
    with pytest.raises(TrainingStateError, match="task_id 非法"):
        update_task(bad_id, status=STATUS_SUCCESS)


def test_list_tasks_sorted_and_isolated(state_paths, tmp_path, monkeypatch):
    t1 = create_task("xgboost", mode="full")
    t2 = create_task("codebert-finetune", mode="full")
    assert len(list_tasks()) == 2

    # 手工把 t1 的 started_at 改到未来 → 必须排在最前（倒序）
    tasks_dir, _ = state_paths
    f1 = tasks_dir / f"{t1['task_id']}.json"
    data = json.loads(f1.read_text(encoding="utf-8"))
    data["started_at"] = "2099-01-01 00:00:00"
    f1.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tasks = list_tasks()
    assert tasks[0]["task_id"] == t1["task_id"]
    assert {t["task_id"] for t in tasks} == {t1["task_id"], t2["task_id"]}


def test_list_tasks_missing_dir_is_empty(state_paths):
    assert list_tasks() == []


# ---------------------------------------------------------------
# 只读 API（GET /training/tasks）
# ---------------------------------------------------------------

@pytest.fixture
def client(state_paths):
    app = FastAPI()
    app.include_router(training_router, prefix="/training")
    return TestClient(app)


def test_api_list_and_get(client, state_paths):
    task = create_task("codebert-finetune", mode="full",
                       dataset_version="dataset_v002")

    resp = client.get("/training/tasks")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["tasks"][0]["task_id"] == task["task_id"]

    resp = client.get(f"/training/tasks/{task['task_id']}")
    assert resp.status_code == 200
    assert resp.json()["dataset_version"] == "dataset_v002"


def test_api_get_missing_task_404(client, state_paths):
    resp = client.get("/training/tasks/definitely_missing_task_001")
    assert resp.status_code == 404


def test_api_get_invalid_task_id_400(client, state_paths):
    # 含空格 → 不满足 task_id 白名单正则 → 400
    resp = client.get("/training/tasks/bad%20id")
    assert resp.status_code == 400
