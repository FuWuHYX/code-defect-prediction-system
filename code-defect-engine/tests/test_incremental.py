"""增量训练测试（CPU，无 DB / 无真实模型依赖）。

覆盖（规格二十七 incremental 组）：
    - XGBoost continuation：base + 增量 fit 只新增树（200 → 400）
    - 新模型版本化：v2_incremental / v3_incremental，旧模型文件字节不变
    - 类别防灾：混合集单类拒绝；纯新增单类 + 回放两类 → 仅警告不拒绝
    - REPLAY_RATIO 回放：比例公式 / 无回放 / 旧样本不足 / 非法 ratio / 空新增
    - dataset_delta：新增 / 移除 / 标签变更
    - 评估口径与 v1_vs_v2 报告（scopes / 泄漏标注 / 差值 / CSV 扁平行）
    - SGDClassifier partial_fit 增量 + Pipeline 版本化保存
"""

import csv
import hashlib
import json

import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.dataset_versioning.builder import DatasetSample
from app.incremental.delta import (
    IncrementalDataError,
    build_replay_mix,
    compute_dataset_delta,
)
from app.incremental.evaluation import (
    build_eval_scopes,
    build_report,
    evaluate_scopes,
    write_v1_vs_v2,
)
from app.incremental.trainer import (
    IncrementalTrainError,
    check_incremental_balance,
    increment_sgd,
    increment_xgboost,
    load_base_pipeline,
    save_sgd_incremental,
    save_xgb_incremental,
)
from app.model import xgboost_trainer

DIM = 15


def _data(n, seed, flip=False):
    """两类可分的假 JIT 特征（n/2 正 + n/2 负）。"""
    rng = np.random.default_rng(seed)
    half = n // 2
    X = np.vstack([
        rng.normal(loc=0.0, scale=1.0, size=(half, DIM)),
        rng.normal(loc=2.5, scale=1.0, size=(n - half, DIM)),
    ])
    y = np.array([0] * half + [1] * (n - half))
    if flip:
        y = y[::-1].copy()
    return X, y


# ---------------------------------------------------------------
# XGBoost 增量：continuation + 版本化 + 旧模型保护
# ---------------------------------------------------------------

def test_xgboost_incremental_adds_trees(tmp_path):
    import xgboost as xgb

    X1, y1 = _data(40, seed=1)
    X2, y2 = _data(20, seed=2, flip=True)
    base_path = tmp_path / "xgboost-code_v1.json"

    v1 = xgb.XGBClassifier(n_estimators=200, max_depth=6, learning_rate=0.1,
                           random_state=42)
    v1.fit(X1, y1)
    xgboost_trainer.save_model(v1, base_path)
    assert v1.get_num_boosting_rounds() == 200

    model, spw, params = increment_xgboost(base_path, X2, y2, seed=42)
    # 只新增 BASELINE_PARAMS.n_estimators 棵树，旧树全部保留
    # （sklearn 包装器的 get_num_boosting_rounds 只反映自身 n_estimators，
    #   必须查底层 booster 的真实树数）
    assert model.get_booster().num_boosted_rounds() == 400
    assert spw == pytest.approx(1.0)
    assert params["n_estimators"] == 200


def test_save_xgb_incremental_versions_and_preserves_base(tmp_path):
    import xgboost as xgb

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    X1, y1 = _data(40, seed=1)
    X2, y2 = _data(20, seed=2, flip=True)
    base_path = models_dir / "xgboost-code_v1.json"

    v1 = xgb.XGBClassifier(n_estimators=200, max_depth=6, learning_rate=0.1)
    v1.fit(X1, y1)
    xgboost_trainer.save_model(v1, base_path)
    base_digest = hashlib.sha256(base_path.read_bytes()).hexdigest()

    model, spw, params = increment_xgboost(base_path, X2, y2)

    fp, meta = save_xgb_incremental(
        model, stem="xgboost-code", models_dir=models_dir,
        base_model_code="XGBOOST_CODE", base_version_label="v1",
        base_model_path=base_path, base_dataset_version="dataset_v001",
        new_dataset_version="dataset_v002", incremental_samples=len(y2),
        replay_samples=6, replay_ratio=0.3, scale_pos_weight=spw,
        params=params,
    )
    assert fp.name == "xgboost-code_v2_incremental.json"
    assert fp.exists()
    sidecar = models_dir / "xgboost-code_v2_incremental.meta.json"
    assert sidecar.exists()
    with open(sidecar, encoding="utf-8") as fh:
        on_disk = json.load(fh)
    assert meta["model_version"] == "v2_incremental"
    assert on_disk["model_version"] == "v2_incremental"
    assert on_disk["base_dataset"] == "dataset_v001"
    assert on_disk["dataset_version"] == "dataset_v002"
    assert on_disk["incremental_samples"] == len(y2)
    assert on_disk["replay_ratio"] == 0.3
    assert on_disk["base_model"].endswith("xgboost-code_v1.json")

    # 旧模型字节不变（old model preserved）
    assert hashlib.sha256(base_path.read_bytes()).hexdigest() == base_digest

    # 第二次保存自动递增到 v3（v1 / v2_incremental 都计入版本序列）
    fp3, meta3 = save_xgb_incremental(
        model, stem="xgboost-code", models_dir=models_dir,
        base_model_code="XGBOOST_CODE", base_version_label="v2_incremental",
        base_model_path=fp, base_dataset_version="dataset_v002",
        new_dataset_version="dataset_v003", incremental_samples=len(y2),
        replay_samples=0, replay_ratio=0.0, scale_pos_weight=spw,
        params=params,
    )
    assert fp3.name == "xgboost-code_v3_incremental.json"
    assert meta3["model_version"] == "v3_incremental"
    assert hashlib.sha256(base_path.read_bytes()).hexdigest() == base_digest


def test_increment_xgboost_missing_base(tmp_path):
    X, y = _data(20, seed=3)
    with pytest.raises(IncrementalTrainError):
        increment_xgboost(tmp_path / "nope.json", X, y)


# ---------------------------------------------------------------
# 类别防灾
# ---------------------------------------------------------------

def test_balance_rejects_single_class(tmp_path):
    with pytest.raises(IncrementalTrainError, match="单一类别"):
        check_incremental_balance(np.array([1, 1, 1, 1]))
    with pytest.raises(IncrementalTrainError, match="单一类别"):
        check_incremental_balance(np.array([1, 1]), y_replay=np.array([1, 1]))

    # increment_xgboost：base 文件存在但 y 单类 → 训练前拒绝
    import xgboost as xgb

    X, y = _data(20, seed=4)
    base_path = tmp_path / "base.json"
    m = xgb.XGBClassifier(n_estimators=5, max_depth=2)
    m.fit(X, y)
    xgboost_trainer.save_model(m, base_path)
    with pytest.raises(IncrementalTrainError, match="单一类别"):
        increment_xgboost(base_path, X, np.ones(len(y), dtype=int))


def test_balance_pure_new_single_class_with_replay_ok():
    # 纯新增全为正类 + 回放含负类 → 混合两类俱全，仅警告不拒绝
    stats = check_incremental_balance(
        np.array([1, 1, 1]), y_replay=np.array([0, 0])
    )
    assert stats.new_positive == 3 and stats.new_negative == 0
    assert stats.mixed_negative == 2
    assert stats.new_positive_ratio == 1.0
    d = stats.as_dict()
    assert d["mixed_positive"] == 3 and d["replay_negative"] == 2


# ---------------------------------------------------------------
# REPLAY_RATIO 回放
# ---------------------------------------------------------------

def test_build_replay_mix_ratio_formula():
    new = [f"n{i}" for i in range(10)]
    old = [f"o{i}" for i in range(10)]

    # r=0.3 → replay = round(10 * 0.3 / 0.7) = 4 → mixed 14
    mixed, used = build_replay_mix(new, old, replay_ratio=0.3, seed=42)
    assert used == 4 and len(mixed) == 14
    assert mixed[:10] == new, "新样本必须全部保留在混合集前段"
    replay_part = mixed[10:]
    assert len(set(replay_part)) == 4, "回放抽样不放回"
    assert all(s.startswith("o") for s in replay_part)

    # r=0 → 不回放
    mixed0, used0 = build_replay_mix(new, old, replay_ratio=0.0, seed=42)
    assert used0 == 0 and mixed0 == new

    # 旧样本不足 → replay = min(len(old), 需求量)
    few_old = ["o0", "o1"]
    mixed2, used2 = build_replay_mix(new, few_old, replay_ratio=0.5, seed=42)
    assert used2 == 2 and len(mixed2) == 12


def test_build_replay_mix_invalid_inputs():
    new = ["n0", "n1"]
    old = ["o0"]
    with pytest.raises(IncrementalDataError, match="replay_ratio"):
        build_replay_mix(new, old, replay_ratio=1.0)
    with pytest.raises(IncrementalDataError, match="replay_ratio"):
        build_replay_mix(new, old, replay_ratio=-0.1)
    with pytest.raises(IncrementalDataError, match="新增训练样本为空"):
        build_replay_mix([], old, replay_ratio=0.3)


# ---------------------------------------------------------------
# dataset_delta
# ---------------------------------------------------------------

def _ds_dict(cid, label, project="pa"):
    return {
        "commit_id": cid, "commit_hash": f"h{cid}", "project_id": 1,
        "project_key": project, "text": f"commit {cid} diff", "label": label,
        "label_source": "SZZ", "commit_time": f"2025-01-{cid % 28 + 1:02d}",
        "jit": [0.1] * DIM, "fingerprint": f"fp{cid}",
        "duplicate_group": "", "duplicate_reason": "", "used_in_split": True,
    }


def _write_version(root, version, samples):
    vdir = root / version
    vdir.mkdir(parents=True)
    with open(vdir / "samples.json", "w", encoding="utf-8") as fh:
        json.dump({"samples": samples}, fh, ensure_ascii=False)


def test_compute_dataset_delta(tmp_path):
    root = tmp_path / "datasets"
    base = [_ds_dict(i, i % 2) for i in range(1, 11)]      # 1..10
    new = [_ds_dict(i, i % 2) for i in range(1, 9)]        # 1..8（9/10 移除）
    new.append(_ds_dict(11, 1))
    new.append(_ds_dict(12, 0))
    # id=5 标签翻转（审计记录，不静默改写）：base 为 1 → new 改为 0
    for s in new:
        if s["commit_id"] == 5:
            s["label"] = 0
    _write_version(root, "dataset_v001", base)
    _write_version(root, "dataset_v002", new)

    delta = compute_dataset_delta("dataset_v001", "dataset_v002", root)
    assert delta.new_ids == [11, 12]
    assert delta.removed_ids == [9, 10]
    assert delta.updated_labels == [
        {"commit_id": 5, "old_label": 1, "new_label": 0}
    ]
    d = delta.as_dict()
    assert d["new_sample_count"] == 2 and d["removed_sample_count"] == 2
    assert d["updated_label_count"] == 1


# ---------------------------------------------------------------
# 评估口径 + v1_vs_v2 报告
# ---------------------------------------------------------------

def _ds(i, label, project="pa"):
    return DatasetSample(
        commit_id=i, commit_hash=f"h{i}", project_id=1, project_key=project,
        text=f"commit {i}", label=label, label_source="SZZ",
        commit_time=f"2025-02-{i % 28 + 1:02d}",
        jit=[float((i * 3 + k) % 7) / 2.0 for k in range(DIM)],
    )


def _feature_builder(samples):
    X = np.array([s.jit for s in samples], dtype=float)
    y = np.array([int(s.label) for s in samples])
    return X, y


def test_build_eval_scopes_and_leakage_note():
    base_test = [_ds(101 + i, i % 2) for i in range(6)]
    new_val = [_ds(201 + i, (i + 1) % 2) for i in range(4)]
    new_test = [_ds(301 + i, i % 2) for i in range(4)]
    holdout = [_ds(401 + i, i % 2, project="pz") for i in range(4)]

    scopes = build_eval_scopes(
        base_test, new_val, new_test,
        new_train_ids=[102, 103, 201], holdout_samples=holdout,
    )
    assert set(scopes) == {
        "old_test", "new_val", "new_test", "combined_test", "project_holdout"
    }
    # 泄漏统计：old_test 中 2 条（102/103）进入新 train 段
    assert "2 条已进入" in scopes["old_test"]["note"]
    assert "训练泄漏" in scopes["old_test"]["note"]
    # combined_test 去重合并并排序
    combined_ids = [s.commit_id for s in scopes["combined_test"]["samples"]]
    assert combined_ids == [101, 102, 103, 104, 105, 106, 301, 302, 303, 304]
    assert scopes["project_holdout"]["samples"] == holdout

    # 不提供 holdout → 无该口径
    scopes_min = build_eval_scopes(base_test, new_val, new_test)
    assert "project_holdout" not in scopes_min
    # 无泄漏时 note 不含泄漏统计
    assert "条已进入" not in scopes_min["old_test"]["note"]


def test_evaluate_report_and_write_v1_vs_v2(tmp_path):
    base_test = [_ds(101 + i, i % 2) for i in range(6)]
    new_val = [_ds(201 + i, (i + 1) % 2) for i in range(4)]
    new_test = [_ds(301 + i, i % 2) for i in range(4)]

    scopes = build_eval_scopes(base_test, new_val, new_test,
                               new_train_ids=[102])
    Xv, yv = _feature_builder(new_val)
    Xt, yt = _feature_builder(new_test)
    v1 = LogisticRegression().fit(Xv, yv)
    v2 = LogisticRegression(C=10.0).fit(Xt, yt)

    ev1 = evaluate_scopes(v1, scopes, _feature_builder)
    ev2 = evaluate_scopes(v2, scopes, _feature_builder)
    for scope in scopes:
        assert ev1[scope]["n_samples"] == len(scopes[scope]["samples"])
        assert ev2[scope]["n_samples"] == ev1[scope]["n_samples"]
        assert "accuracy" in ev2[scope]

    delta = {"new_samples": [301], "removed_samples": [],
             "updated_labels": []}
    payload = build_report(
        family="xgboost-code",
        base_model_path="models/xgboost-code_v1.json",
        base_version_label="v1",
        new_model_path="models/xgboost-code_v2_incremental.json",
        new_version_label="v2_incremental",
        base_dataset_version="dataset_v001",
        new_dataset_version="dataset_v002",
        delta=delta, class_stats={"new_positive": 2, "new_negative": 2},
        replay_ratio=0.3, replay_samples=4, incremental_samples=10,
        train_seconds=1.234, scopes_v1=ev1, scopes_v2=ev2,
        extra={"seed": 42},
    )
    assert payload["v2_minus_v1"].keys() == ev2.keys()
    for scope in ev2:
        diff = payload["v2_minus_v1"][scope]["accuracy"]
        expected = round(ev2[scope]["accuracy"] - ev1[scope]["accuracy"], 6)
        assert diff == pytest.approx(expected)
    assert payload["models"]["v1_base"]["version"] == "v1"
    assert payload["models"]["v2_incremental"]["version"] == "v2_incremental"
    assert payload["replay"]["replay_samples"] == 4
    assert payload["seed"] == 42
    cm = payload["confusion_matrices"]["old_test"]["v1"]
    assert len(cm) == 2 and len(cm[0]) == 2

    out = write_v1_vs_v2(
        payload,
        json_path=tmp_path / "v1_vs_v2.json",
        csv_path=tmp_path / "v1_vs_v2.csv",
    )
    assert (tmp_path / "v1_vs_v2.json").exists()
    assert (tmp_path / "v1_vs_v2.csv").exists()
    with open(tmp_path / "v1_vs_v2.csv", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    # 2 个模型 × 4 个口径
    assert len(rows) == 8
    assert set(rows[0].keys()) >= {
        "family", "model", "scope", "n_samples", "accuracy", "f1", "tn", "tp"
    }
    assert {r["model"] for r in rows} == {"v1", "v2"}


# ---------------------------------------------------------------
# SGD 增量（SEMANTIC_SGD / FUSION_SGD）
# ---------------------------------------------------------------

def test_sgd_incremental_partial_fit_and_save(tmp_path):
    import joblib

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    X1, y1 = _data(40, seed=5, flip=True)
    X2, y2 = _data(20, seed=6)
    base_path = models_dir / "codebert-semantic-sgd_v0.joblib"

    base_pipeline = Pipeline([
        ("scaler", StandardScaler()), ("classifier", LogisticRegression()),
    ]).fit(X1, y1)
    joblib.dump(base_pipeline, base_path)

    pipeline = load_base_pipeline(base_path)
    scaler = pipeline.named_steps["scaler"]

    sgd = increment_sgd(scaler, X2, y2, seed=42, epochs=2)
    assert sgd.coef_.shape == (1, DIM)
    proba = sgd.predict_proba(scaler.transform(X2))
    assert proba.shape == (len(y2), 2)

    fp, meta = save_sgd_incremental(
        scaler, sgd, stem="codebert-semantic-sgd", models_dir=models_dir,
        model_code="CODEBERT_SEMANTIC_SGD", model_name="CodeBERT Semantic SGD",
        base_model_path=base_path, base_dataset_version="dataset_v001",
        new_dataset_version="dataset_v002", incremental_samples=len(y2),
        replay_samples=6, replay_ratio=0.3, epochs=2, seed=42,
    )
    assert fp.name == "codebert-semantic-sgd_v1_incremental.joblib"
    assert fp.exists()
    assert meta["model_kind"] == "SGD_INCREMENTAL"
    assert meta["sgd_loss"] == "log_loss"
    assert meta["partial_fit_epochs"] == 2
    assert meta["base_dataset"] == "dataset_v001"

    # 落盘 Pipeline 可直接加载推理（新模型版本可用）
    loaded = joblib.load(fp)
    assert list(loaded.named_steps) == ["scaler", "classifier"]
    assert loaded.named_steps["classifier"].loss == "log_loss"
    preds = loaded.predict(X2)
    assert set(np.unique(preds)) <= {0, 1}

    # 旧 base 模型文件不被覆盖
    reloaded_base = joblib.load(base_path)
    assert reloaded_base.named_steps["classifier"].__class__ is LogisticRegression


def test_increment_sgd_rejects_single_class():
    X, _ = _data(10, seed=7)
    scaler = StandardScaler().fit(X)
    with pytest.raises(IncrementalTrainError):
        increment_sgd(scaler, X, np.zeros(10, dtype=int), epochs=1)
