"""Final Fusion Web 化训练内部接口测试（不执行真实训练，全部 mock）。

覆盖：
- POST /internal/fusion/train 训练前校验通过 → 任务 PENDING/RUNNING → SUCCESS，
  落库结果含 LR / XGBOOST 两个候选与指标；
- 数据集校验失败 / 标签缺类 → code=400 且不启动任务；
- 已有任务执行中 → code=409；
- GET 未知任务 → code=404；
- 开启内部鉴权后无 X-Engine-Token → 401。
"""

import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import fusion_training_api as mod
from app.core.config import settings
from app.fusion.fusion_data import FusionDataError
from main import ENGINE_TOKEN_HEADER, app

client = TestClient(app)

TEST_TOKEN = "unit-test-engine-internal-token"


# ---------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------

def _stats(n_total, n_pos, train_pos, test_pos, val_pos=1):
    def part(total, defect):
        return {"total": total, "normal": total - defect, "defect": defect}

    return {
        "total": n_total, "normal": n_total - n_pos, "defect": n_pos,
        "train": part(n_total - 10, train_pos),
        "val": part(5, val_pos),
        "test": part(5, test_pos),
    }


GOOD_AUDIT = {
    "overall": {
        "total_rows": 20, "is_deleted_0": 20, "is_deleted_1": 0,
        "defect_label_0": 15, "defect_label_1": 5, "defect_label_null": 0,
    },
    "by_label_source": {"DATASET": {"total": 20}},
}


def _fake_record(code, name, framework, version="v9"):
    return SimpleNamespace(
        model_code=code, model_name=name, model_type="FUSION",
        version=version, framework=framework, model_info_id=99,
        model_path=f"models/{code}.bin", train_samples=10, val_samples=5,
        test_samples=5,
        metrics={"accuracy": 0.8, "precision": 0.7, "recall": 0.6,
                 "f1": 0.65, "roc_auc": 0.7, "pr_auc": 0.5,
                 "confusion_matrix": [[3, 1], [1, 0]]},
        val_metrics={"f1": 0.55, "roc_auc": 0.6},
        train_time_ms=123,
    )


def _fake_out():
    return {
        "lr": _fake_record("FINAL_FUSION_LR", "Final Fusion-LR", "scikit-learn"),
        "xgb": _fake_record("FINAL_FUSION_XGBOOST", "Final Fusion-XGBoost",
                            "XGBoost"),
        "experiment": {
            "sample_statistics": _stats(20, 5, 3, 1),
            "feature_dimensions": {"fusion_dim": 783},
            "runtime_seconds": 0.123,
        },
    }


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    """每个用例独立任务目录 + 清空内存任务，mock 所有重依赖。"""
    monkeypatch.setattr(mod.store, "tasks_dir", tmp_path)
    monkeypatch.setattr(mod.store, "_tasks", {})
    monkeypatch.setattr(mod, "connect_db",
                        lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(mod, "audit_labels",
                        lambda conn, persist=False: GOOD_AUDIT)
    monkeypatch.setattr(mod, "build_final_fusion_comparison",
                        lambda lr, xgb: {})
    yield


def _arrays_factory(stats=None):
    return SimpleNamespace(stats=lambda: stats or _stats(20, 5, 3, 1))


def _wait_terminal(task_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/internal/fusion/tasks/{task_id}").json()["data"]
        if body["status"] in ("SUCCESS", "FAILED"):
            return body
        time.sleep(0.03)
    raise AssertionError(f"task {task_id} never reached terminal state")


# ---------------------------------------------------------------
# 用例
# ---------------------------------------------------------------

def test_train_success_flow(isolated_store, monkeypatch):
    monkeypatch.setattr(mod, "load_fusion_arrays",
                        lambda *a, **k: _arrays_factory())
    monkeypatch.setattr(mod, "run_final_fusion",
                        lambda **k: _fake_out())

    resp = client.post("/internal/fusion/train")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    task_id = body["data"]["taskId"]
    assert task_id.startswith("fusion_train_")

    task = _wait_terminal(task_id)
    assert task["status"] == "SUCCESS"
    assert task["percent"] == 100
    result = task["result"]
    codes = [m["modelCode"] for m in result["models"]]
    assert codes == ["FINAL_FUSION_LR", "FINAL_FUSION_XGBOOST"]
    assert all(m["modelInfoId"] == 99 for m in result["models"])
    assert result["featureDimensions"]["fusion_dim"] == 783
    # 训练前校验的标签 / 数据集快照随任务留存
    assert task["stats"]["labels"]["positive"] == 5
    assert task["stats"]["dataset"]["train"]["defect"] == 3
    # 步骤全部完成
    assert all(s["status"] == "done" for s in task["steps"])


def test_precheck_dataset_error_returns_400(isolated_store, monkeypatch):
    def boom(*a, **k):
        raise FusionDataError("fusion 数据文件不存在：x.npz")

    monkeypatch.setattr(mod, "load_fusion_arrays", boom)

    body = client.post("/internal/fusion/train").json()
    assert body["code"] == 400
    assert "训练前校验失败" in body["message"]
    assert mod.store.list() == []


def test_precheck_single_class_returns_400(isolated_store, monkeypatch):
    # test 段无正样本
    stats = _stats(20, 2, 2, 0)
    monkeypatch.setattr(mod, "load_fusion_arrays",
                        lambda *a, **k: _arrays_factory(stats))

    body = client.post("/internal/fusion/train").json()
    assert body["code"] == 400
    assert "test" in body["message"]


def test_precheck_db_labels_single_class_returns_400(isolated_store,
                                                     monkeypatch):
    monkeypatch.setattr(mod, "load_fusion_arrays",
                        lambda *a, **k: _arrays_factory())
    bad_audit = {
        "overall": {"total_rows": 20, "is_deleted_0": 20, "is_deleted_1": 0,
                    "defect_label_0": 20, "defect_label_1": 0,
                    "defect_label_null": 0},
        "by_label_source": {},
    }
    monkeypatch.setattr(mod, "audit_labels",
                        lambda conn, persist=False: bad_audit)

    body = client.post("/internal/fusion/train").json()
    assert body["code"] == 400
    assert "正样本或负样本" in body["message"]


def test_concurrent_train_returns_409(isolated_store, monkeypatch):
    monkeypatch.setattr(mod, "load_fusion_arrays",
                        lambda *a, **k: _arrays_factory())
    gate = threading.Event()

    def slow_run(**kwargs):
        gate.wait(timeout=5)
        return _fake_out()

    monkeypatch.setattr(mod, "run_final_fusion", slow_run)

    first = client.post("/internal/fusion/train").json()
    assert first["code"] == 200
    first_id = first["data"]["taskId"]

    second = client.post("/internal/fusion/train").json()
    assert second["code"] == 409
    assert second["data"]["taskId"] == first_id

    gate.set()
    task = _wait_terminal(first_id)
    assert task["status"] == "SUCCESS"


def test_get_unknown_task_returns_404(isolated_store):
    body = client.get("/internal/fusion/tasks/fusion_train_not_exist").json()
    assert body["code"] == 404


def test_list_tasks(isolated_store, monkeypatch):
    monkeypatch.setattr(mod, "load_fusion_arrays",
                        lambda *a, **k: _arrays_factory())
    monkeypatch.setattr(mod, "run_final_fusion", lambda **k: _fake_out())
    task_id = client.post("/internal/fusion/train").json()["data"]["taskId"]
    _wait_terminal(task_id)

    body = client.get("/internal/fusion/tasks").json()
    assert body["code"] == 200
    assert body["data"]["total"] == 1
    assert body["data"]["tasks"][0]["task_id"] == task_id


def test_train_failure_marks_failed(isolated_store, monkeypatch):
    monkeypatch.setattr(mod, "load_fusion_arrays",
                        lambda *a, **k: _arrays_factory())

    def crash(**kwargs):
        raise RuntimeError("xgb boom")

    monkeypatch.setattr(mod, "run_final_fusion", crash)
    task_id = client.post("/internal/fusion/train").json()["data"]["taskId"]

    task = _wait_terminal(task_id)
    assert task["status"] == "FAILED"
    assert "xgb boom" in task["error"]


def test_internal_auth_required(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "INTERNAL_TOKEN", TEST_TOKEN)
    resp = client.post("/internal/fusion/train")
    assert resp.status_code == 401
    assert resp.json()["errorCode"] == "ENGINE_UNAUTHORIZED"

    # 携带正确 token 后进入业务逻辑（无任务活动 → 200；此处仅验证放行，
    # precheck 依赖真实数据，用 400/200 之外的 401 不再出现即可）
    resp2 = client.post(
        "/internal/fusion/train",
        headers={ENGINE_TOKEN_HEADER: TEST_TOKEN},
    )
    assert resp2.status_code == 200
    assert resp2.json()["code"] != 401
