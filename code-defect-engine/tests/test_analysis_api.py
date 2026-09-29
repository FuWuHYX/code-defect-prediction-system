"""模型分析内部接口测试（不连真实 MySQL，全部用假游标）。

覆盖：
- GET /internal/analysis/confusion 阈值混淆矩阵 / 曲线 / 404；
- GET /internal/analysis/global-shap 聚合排序 / 404；
- 项目不存在 404。
"""

import pytest
from fastapi.testclient import TestClient

from app.api import analysis_api as mod
from main import app

client = TestClient(app)


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        text = " ".join(sql.split())
        if "FROM project" in text:
            pid = params[0]
            self.rows = [{"id": pid}] if pid in self.db["projects"] else []
        elif "AVG(ABS(s.shap_value))" in text:
            self.rows = list(self.db["shap_rows"])
        elif "COUNT(DISTINCT c.id)" in text:
            self.rows = [{"n": self.db["commit_count"]}]
        elif "pr.defect_probability" in text:
            self.rows = [{"p": p, "label": lab}
                         for p, lab in self.db["pred_rows"]]
        else:
            self.rows = []

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def close(self):
        pass


class FakeConn:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return FakeCursor(self.db)

    def close(self):
        pass


@pytest.fixture
def patched(monkeypatch):
    db = {
        "projects": {3},
        "pred_rows": [
            (0.90, 1), (0.80, 1), (0.60, 0), (0.20, 0), (0.10, 0),
        ],
        "shap_rows": [
            {"featureName": "lt", "displayName": "行数",
             "sampleCount": 5, "meanAbs": 0.30, "meanSigned": 0.20,
             "positiveRatio": 0.8},
            {"featureName": "age", "displayName": "存活周",
             "sampleCount": 5, "meanAbs": 0.10, "meanSigned": -0.05,
             "positiveRatio": 0.2},
        ],
        "commit_count": 5,
    }
    monkeypatch.setattr(mod, "connect_db", lambda: FakeConn(db))
    return db


def test_confusion_current_and_curve(patched):
    body = client.get(
        "/internal/analysis/confusion?projectId=3&threshold=0.5").json()
    assert body["code"] == 200
    data = body["data"]
    assert data["sampleCount"] == 5
    assert data["positiveCount"] == 2
    cur = data["current"]
    # 0.9/0.8 为正例且≥0.5；0.6 为负例但≥0.5 → FP；0.2/0.1 → TN
    assert cur["tp"] == 2 and cur["tn"] == 2 and cur["fp"] == 1 and cur["fn"] == 0
    assert cur["precision"] == round(2 / 3, 4) and cur["recall"] == 1.0
    # 曲线包含 0.05~0.95 共 19 个采样点且按阈值升序
    thresholds = [c["threshold"] for c in data["curve"]]
    assert thresholds[0] == 0.05 and thresholds[-1] == 0.95
    assert thresholds == sorted(thresholds)
    # 高阈值下概率 0.8 的正例落入 FN
    high = next(c for c in data["curve"] if c["threshold"] == 0.85)
    assert high["tp"] == 1 and high["fn"] == 1 and high["fp"] == 0


def test_confusion_project_missing_404(patched):
    body = client.get(
        "/internal/analysis/confusion?projectId=9&threshold=0.5").json()
    assert body["code"] == 404


def test_confusion_no_samples_404(patched):
    patched["pred_rows"] = []
    body = client.get(
        "/internal/analysis/confusion?projectId=3&threshold=0.5").json()
    assert body["code"] == 404


def test_confusion_bad_threshold_422(patched):
    assert client.get(
        "/internal/analysis/confusion?projectId=3&threshold=1.2"
    ).status_code == 422


def test_global_shap_ranking(patched):
    body = client.get(
        "/internal/analysis/global-shap?projectId=3&topN=16").json()
    assert body["code"] == 200
    data = body["data"]
    assert data["commitCount"] == 5
    names = [f["featureName"] for f in data["features"]]
    # 按 meanAbs 降序
    assert names == ["lt", "age"]
    top = data["features"][0]
    assert top["meanAbs"] == 0.30 and top["positiveRatio"] == 0.8


def test_global_shap_project_missing_404(patched):
    body = client.get(
        "/internal/analysis/global-shap?projectId=404").json()
    assert body["code"] == 404
