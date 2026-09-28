"""在线 Final Fusion 预测 + SHAP 解释测试。

覆盖：
- 默认模型解析（is_default 优先 / 文件缺失跳过 / 空候选报错）
- SHAP：TreeExplainer / LinearExplainer、15 维 JIT 可读排名、768 维语义聚合、
  base+Σ=logit(p)、NaN/维度保护、Top N
- 编排：成功（SHAP 成功）/ SHAP 失败隔离 / top_n 非法 / 预测错误码透传
- HTTP：POST /api/engine/predict/{id} 成功协议、失败 errorCode、422
"""

import math
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.fusion.fusion_explainer import (
    FusionExplainer,
    FusionShapError,
    SEMANTIC_FEATURE_NAME,
)
from app.fusion.fusion_predictor import (
    FusionInferenceError,
    FusionPrediction,
    FusionPredictor,
)
from app.fusion.model_resolver import resolve_default_fusion_model
from app.fusion.online_predict import execute_online_prediction
from app.schemas.fusion_predict_schema import FusionOnlinePredictResponse
from main import app

JIT_DIM = 15
FUSION_DIM = 783


# ---------------------------------------------------------------
# 合成数据 / 模型
# ---------------------------------------------------------------

def _make_dataset(n=80, seed=7):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, FUSION_DIM)).astype(np.float32)
    # JIT 第 0 维 + 语义区第 700 维带信号，保证可学且两个分区贡献非零
    logit = 1.8 * X[:, 0] + 1.5 * X[:, 700] + rng.normal(scale=0.5, size=n)
    y = (logit > 0).astype(int)
    return X, y


def _fit_lr(X, y):
    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("logreg", LogisticRegression(max_iter=2000, class_weight="balanced")),
    ])
    pipe.fit(X, y)
    return pipe


def _fit_xgb(X, y):
    from xgboost import XGBClassifier

    m = XGBClassifier(n_estimators=50, max_depth=3, eval_metric="logloss")
    m.fit(X, y)
    return m


class _StubPredictor:
    """FusionExplainer 所需的最小 predictor 接口。"""

    def __init__(self, kind, model):
        self.kind = kind
        self._model = model

    def _ensure_model(self):
        return None


@pytest.fixture(scope="module")
def dataset():
    return _make_dataset()


@pytest.fixture(scope="module")
def lr_model(dataset):
    X, y = dataset
    return _fit_lr(X, y)


@pytest.fixture(scope="module")
def xgb_model(dataset):
    X, y = dataset
    return _fit_xgb(X, y)


def _explainer(kind, model, background):
    ex = FusionExplainer(_StubPredictor(kind, model))
    ex._background = np.asarray(background, dtype=np.float32)
    return ex


# ---------------------------------------------------------------
# 模型解析
# ---------------------------------------------------------------

class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.sql, self.params = sql, params

    def fetchall(self):
        return self._rows


class _FakeConn:
    def __init__(self, rows):
        self.cursor_obj = _FakeCursor(rows)

    def cursor(self):
        return self.cursor_obj

    def close(self):
        pass


def _row(id, code, path, is_default=0, version="v1"):
    return {
        "id": id, "model_name": code, "model_code": code,
        "model_version": version, "file_path": path,
        "is_default": is_default, "status": 1,
    }


def test_resolver_prefers_is_default(tmp_path):
    f = tmp_path / "m.json"
    f.write_text("x")
    # 顺序：is_default 行 id 较小也应优先
    rows = [
        _row(36, "FINAL_FUSION_XGBOOST", str(f), is_default=0),
        _row(35, "FINAL_FUSION_LR", str(f), is_default=1),
    ]
    # SQL 已保证排序，这里模拟排序后结果
    rows = sorted(rows, key=lambda r: r["is_default"], reverse=True)
    picked = resolve_default_fusion_model(_FakeConn(rows))
    assert picked.model_id == 35
    assert picked.kind == "lr"
    assert picked.is_default is True


def test_resolver_fallback_latest_when_no_default(tmp_path):
    f = tmp_path / "m.json"
    f.write_text("x")
    # 模拟 SQL ORDER BY is_default DESC, id DESC 的返回顺序
    rows = [
        _row(36, "FINAL_FUSION_XGBOOST", str(f), is_default=0),
        _row(35, "FINAL_FUSION_LR", str(f), is_default=0),
    ]
    picked = resolve_default_fusion_model(_FakeConn(rows))
    assert picked.model_id == 36
    assert picked.kind == "xgboost"


def test_resolver_skips_missing_file_and_unknown_code(tmp_path):
    f = tmp_path / "ok.joblib"
    f.write_text("x")
    rows = [
        _row(3, "fusion_model", "models/fusion/missing.pt", is_default=1),
        _row(36, "FINAL_FUSION_XGBOOST", str(tmp_path / "missing.json")),
        _row(35, "FINAL_FUSION_LR", str(f)),
    ]
    picked = resolve_default_fusion_model(_FakeConn(rows))
    assert picked.model_id == 35


def test_resolver_no_rows_raises():
    with pytest.raises(FusionInferenceError) as ei:
        resolve_default_fusion_model(_FakeConn([]))
    assert ei.value.error_code == "MODEL_NOT_FOUND"


def test_resolver_all_files_missing_raises(tmp_path):
    rows = [_row(35, "FINAL_FUSION_LR", str(tmp_path / "nope.joblib"))]
    with pytest.raises(FusionInferenceError) as ei:
        resolve_default_fusion_model(_FakeConn(rows))
    assert ei.value.error_code == "MODEL_NOT_FOUND"


# ---------------------------------------------------------------
# SHAP
# ---------------------------------------------------------------

@pytest.mark.parametrize("kind,fixture_name,etype", [
    ("lr", "lr_model", "LinearExplainer"),
    ("xgboost", "xgb_model", "TreeExplainer"),
])
def test_shap_structure_and_additivity(request, dataset, kind, fixture_name, etype):
    X, y = dataset
    model = request.getfixturevalue(fixture_name)
    ex = _explainer(kind, model, X)
    out = ex.explain(X[:1], defect_probability=0.5)

    assert out.explainer_type == etype
    assert out.value_unit == "LOG_ODDS"
    assert len(out.jit_contributions) == JIT_DIM
    # 排名 1..15 且按 |贡献| 严格不增
    ranks = [c.rank for c in out.jit_contributions]
    assert ranks == list(range(1, 16))
    abses = [c.abs_shap_value for c in out.jit_contributions]
    assert abses == sorted(abses, reverse=True)
    # 可读字段
    first = out.jit_contributions[0]
    assert first.feature_name  # la/ld/...
    assert first.feature_display_name
    assert first.contribution in ("RISK", "SAFE", "NEUTRAL")
    assert math.isfinite(first.shap_value)
    # 语义聚合
    assert math.isfinite(out.semantic_total_contribution)
    assert out.semantic_feature.feature_name == SEMANTIC_FEATURE_NAME
    assert out.semantic_feature.feature_value is None
    # base + JIT和 + 语义和 ≈ prediction_value（783 维全覆盖）
    jit_sum = sum(c.shap_value for c in out.jit_contributions)
    recomputed = out.base_value + jit_sum + out.semantic_total_contribution
    assert abs(recomputed - out.prediction_value) < 1e-3
    assert out.defect_probability == 0.5


def test_shap_rejects_bad_shape(dataset, lr_model):
    X, _ = dataset
    ex = _explainer("lr", lr_model, X)
    with pytest.raises(FusionShapError):
        ex.explain(np.zeros((1, 100), dtype=np.float32), 0.5)


def test_shap_rejects_non_finite(dataset, lr_model):
    X, _ = dataset
    ex = _explainer("lr", lr_model, X)
    bad = X[:1].copy()
    bad[0, 3] = np.nan
    with pytest.raises(FusionShapError):
        ex.explain(bad, 0.5)


def test_shap_signs_consistent(dataset, lr_model):
    """正 shap → RISK，负 → SAFE。"""
    X, _ = dataset
    ex = _explainer("lr", lr_model, X)
    out = ex.explain(X[:1], 0.5)
    for c in out.jit_contributions:
        expect = "RISK" if c.shap_value > 0 else "SAFE"
        assert c.contribution == expect


def test_shap_zero_is_neutral():
    """|shap| <= 1e-8 必须判定为 NEUTRAL，而不是 SAFE（降风险）。"""
    from app.fusion.fusion_explainer import (
        CONTRIBUTION_NEUTRAL,
        CONTRIBUTION_RISK,
        CONTRIBUTION_SAFE,
        SHAP_EPSILON,
        _contribution_label,
    )

    assert _contribution_label(0.0) == CONTRIBUTION_NEUTRAL
    assert _contribution_label(SHAP_EPSILON) == CONTRIBUTION_NEUTRAL
    assert _contribution_label(-SHAP_EPSILON) == CONTRIBUTION_NEUTRAL
    assert _contribution_label(SHAP_EPSILON * 10) == CONTRIBUTION_RISK
    assert _contribution_label(-SHAP_EPSILON * 10) == CONTRIBUTION_SAFE


# ---------------------------------------------------------------
# 编排 execute_online_prediction
# ---------------------------------------------------------------

def _fake_prediction(p=0.82):
    risk = "HIGH" if p >= 0.7 else ("MEDIUM" if p >= 0.3 else "LOW")
    return FusionPrediction(
        commit_id=62, model_kind="lr", model_name="Final Fusion-LR",
        model_code="FINAL_FUSION_LR", model_version="v1",
        prediction_label=1 if p >= 0.5 else 0,
        defect_probability=p, normal_probability=round(1 - p, 6),
        risk_level=risk, jit_dim=15, embedding_dim=768, fusion_dim=783,
        diff_source="git", text_chars=123, embedding_cache_hit=True,
        sanitized_jit_cells=0,
    )


def _install_resolved(tmp_path, joblib_path):
    from app.fusion.model_resolver import ResolvedFusionModel

    return ResolvedFusionModel(
        model_id=35, model_code="FINAL_FUSION_LR", model_version="v1",
        model_name="Final Fusion-LR", file_path=joblib_path,
        kind="lr", is_default=False,
    )


def test_execute_success_with_shap(monkeypatch, tmp_path, dataset, lr_model):
    import joblib

    from app.fusion import online_predict as op

    X, _ = dataset
    model_path = tmp_path / "final-fusion-lr_v1.joblib"
    joblib.dump(lr_model, model_path)
    resolved = _install_resolved(tmp_path, model_path)
    monkeypatch.setattr(op, "resolve_default_fusion_model", lambda conn=None: resolved)
    monkeypatch.setattr(
        FusionPredictor, "predict_with_features",
        lambda self, cid, conn=None: (_fake_prediction(0.82), X[5:6].copy()),
    )
    monkeypatch.setattr(
        FusionExplainer, "_load_background",
        lambda self: np.asarray(X, dtype=np.float32),
    )

    resp = execute_online_prediction(62, top_n=10, conn=object())
    assert isinstance(resp, FusionOnlinePredictResponse)
    assert resp.model_id == 35
    assert resp.commit_id == 62
    assert 0.0 <= resp.defect_probability <= 1.0
    assert abs(resp.defect_probability + resp.normal_probability - 1.0) < 1e-5
    assert resp.risk_level == "HIGH"
    assert resp.fusion_dim == 783
    assert resp.embedding_cache_hit is True
    assert resp.inference_time_ms >= 0
    assert resp.shap.status == "SUCCESS"
    # Engine 始终返回全部 15 个 JIT 贡献，Top N 截断由 Spring 查询接口负责
    assert len(resp.shap.jit_contributions) == 15
    assert resp.shap.explainer_type == "LinearExplainer"
    assert resp.shap.semantic_feature.feature_name == SEMANTIC_FEATURE_NAME


def test_execute_shap_failure_is_isolated(monkeypatch, tmp_path, dataset, lr_model):
    import joblib

    from app.fusion import online_predict as op

    X, _ = dataset
    model_path = tmp_path / "final-fusion-lr_v1.joblib"
    joblib.dump(lr_model, model_path)
    monkeypatch.setattr(
        op, "resolve_default_fusion_model",
        lambda conn=None: _install_resolved(tmp_path, model_path),
    )
    monkeypatch.setattr(
        FusionPredictor, "predict_with_features",
        lambda self, cid, conn=None: (_fake_prediction(0.2), X[5:6].copy()),
    )

    def _boom(self, X, p):
        raise FusionShapError("boom")

    monkeypatch.setattr(FusionExplainer, "explain", _boom)

    resp = execute_online_prediction(62, conn=object())
    assert resp.prediction_label == 0
    assert resp.shap.status == "FAILED"
    assert resp.shap.error_code == "SHAP_ERROR"
    assert "boom" in resp.shap.error_message


def test_execute_invalid_top_n(monkeypatch, tmp_path, dataset, lr_model):
    from app.fusion import online_predict as op

    monkeypatch.setattr(
        op, "resolve_default_fusion_model",
        lambda conn=None: SimpleNamespace(),
    )
    with pytest.raises(FusionInferenceError) as ei:
        execute_online_prediction(1, top_n=0, conn=object())
    assert ei.value.error_code == "INVALID_ARGUMENT"
    with pytest.raises(FusionInferenceError) as ei:
        execute_online_prediction(1, top_n=16, conn=object())
    assert ei.value.error_code == "INVALID_ARGUMENT"


def test_execute_prediction_error_propagates(monkeypatch):
    from app.fusion import online_predict as op

    monkeypatch.setattr(
        op, "resolve_default_fusion_model",
        lambda conn=None: SimpleNamespace(
            model_id=35, model_code="FINAL_FUSION_LR", model_version="v1",
            model_name="Final Fusion-LR",
            file_path=__file__, kind="lr", is_default=False,
        ),
    )

    def _raise(self, cid, conn=None):
        raise FusionInferenceError("缺 JIT", error_code="FEATURE_NOT_FOUND")

    monkeypatch.setattr(FusionPredictor, "predict_with_features", _raise)
    with pytest.raises(FusionInferenceError) as ei:
        execute_online_prediction(99, conn=object())
    assert ei.value.error_code == "FEATURE_NOT_FOUND"


# ---------------------------------------------------------------
# HTTP 协议
# ---------------------------------------------------------------

client = TestClient(app)


def _ok_response():
    return FusionOnlinePredictResponse(
        commit_id=62, model_id=36, model_code="FINAL_FUSION_XGBOOST",
        model_version="v1", model_name="Final Fusion-XGBoost",
        prediction_label=0, defect_probability=0.2419,
        normal_probability=0.7581, risk_level="LOW",
        inference_time_ms=12, embedding_cache_hit=True, shap=None,
    )


def test_http_predict_success(monkeypatch):
    from app.api import fusion_predict_api as fapi

    monkeypatch.setattr(
        fapi, "execute_online_prediction",
        lambda cid, top_n=10: _ok_response(),
    )
    r = client.post("/api/engine/predict/62")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 200
    d = body["data"]
    assert d["commitId"] == 62
    assert d["modelId"] == 36
    assert d["modelCode"] == "FINAL_FUSION_XGBOOST"
    assert d["riskLevel"] == "LOW"
    assert 0.0 <= d["defectProbability"] <= 1.0
    assert d["fusionDim"] == 783
    assert body.get("errorCode") is None


def test_http_predict_error_envelope(monkeypatch):
    from app.api import fusion_predict_api as fapi

    def _raise(cid, top_n=10):
        raise FusionInferenceError("commit 不存在", error_code="COMMIT_NOT_FOUND")

    monkeypatch.setattr(fapi, "execute_online_prediction", _raise)
    r = client.post("/api/engine/predict/9999")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 500
    assert body["errorCode"] == "COMMIT_NOT_FOUND"
    assert body["data"] is None
    assert "commit 不存在" in body["message"]


def test_http_predict_topn_validation():
    r = client.post("/api/engine/predict/62?top_n=99")
    assert r.status_code == 422
