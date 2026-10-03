"""Final Fusion Classifier 阶段测试。

覆盖：
- 783 维加载校验（15 / 768 / 783、拼接一致）
- NaN/Inf、重复 commit_id、非法 label、split 泄漏、manifest 不一致
- StandardScaler 只 fit train
- LR / XGBoost 训练、指标、模型保存、版本不覆盖
- model_info 注册（FakeConn，不碰真实数据库）
- experiment / comparison 产物
- 离线推理：概率 0~1、风险等级边界、缺 JIT / NaN embedding 保护
"""

import csv
import json
from pathlib import Path

import numpy as np
import pytest

from app.fusion.fusion_config import (
    EMBEDDING_DIM,
    FINAL_FUSION_LR_CODE,
    FINAL_FUSION_LR_STEM,
    FINAL_FUSION_XGB_CODE,
    FINAL_FUSION_XGB_STEM,
    FUSION_DIM,
    FUSION_MODEL_TYPE,
    JIT_DIM,
)
from app.fusion.fusion_data import FusionDataError, load_fusion_arrays
from app.schemas.model_schema import FEATURE_NAMES

# ---------------------------------------------------------------
# 合成 40 样本 fusion 数据（13 正 / 27 负；28/6/6，三段均双类别）
# ---------------------------------------------------------------

N = 40
N_TRAIN, N_VAL, N_TEST = 28, 6, 6


def _labels(ids):
    return np.array([1 if i % 3 == 0 else 0 for i in ids], dtype=np.int64)


def _build_blocks(ids, *, emb_dim=EMBEDDING_DIM, jit_dim=JIT_DIM, seed=11):
    """按 FEATURE_NAMES 顺序造 JIT（la/nf 注入信号）+ 768 维信号 embedding。"""
    rng = np.random.default_rng(seed)
    labels = _labels(ids)
    jit = rng.normal(0, 0.5, (len(ids), jit_dim)).astype(np.float32)
    la_idx = FEATURE_NAMES.index("la")
    nf_idx = FEATURE_NAMES.index("nf")
    jit[:, la_idx] += 3.0 * labels
    jit[:, nf_idx] += 2.0 * labels
    emb = rng.normal(0, 0.3, (len(ids), emb_dim)).astype(np.float32)
    emb[:, 0] += 3.0 * labels
    return jit, emb, labels


@pytest.fixture()
def fusion_artifacts(tmp_path):
    ids = list(range(1, N + 1))
    train_ids, val_ids, test_ids = (
        ids[:N_TRAIN], ids[N_TRAIN:N_TRAIN + N_VAL], ids[N_TRAIN + N_VAL:]
    )
    split = {"train": train_ids, "val": val_ids, "test": test_ids}
    split_json = tmp_path / "final_experiment_split.json"
    split_json.write_text(json.dumps(split), encoding="utf-8")

    tags = (["train"] * N_TRAIN + ["val"] * N_VAL + ["test"] * N_TEST)
    jit, emb, labels = _build_blocks(ids)
    X = np.hstack([jit, emb]).astype(np.float32)
    npz_path = tmp_path / "fusion_dataset.npz"
    np.savez(
        npz_path,
        commit_ids=np.asarray(ids, dtype=np.int64),
        labels=labels,
        split=np.asarray(tags, dtype="<U8"),
        jit_features=jit,
        codebert_embeddings=emb,
        fusion_features=X,
        train_commit_ids=np.asarray(sorted(train_ids)),
        val_commit_ids=np.asarray(sorted(val_ids)),
        test_commit_ids=np.asarray(sorted(test_ids)),
        jit_feature_names=np.asarray(FEATURE_NAMES),
        embedding_version=np.asarray("codebert-base-cls-v1"),
        random_seed=np.int64(42),
        generated_at=np.asarray("2026-09-26 00:00:00"),
    )

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    experiment_json = tmp_path / "final_fusion_experiment.json"
    return type("Artifacts", (), {
        "npz": npz_path, "split_json": split_json, "models_dir": models_dir,
        "experiment_json": experiment_json, "root": tmp_path,
        "ids": ids, "split": split, "labels": labels, "X": X,
    })()


# ---------------------------------------------------------------
# 1. 数据加载 / 维度 / 质检
# ---------------------------------------------------------------

def test_load_ok_and_dims_783(fusion_artifacts):
    a = load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)
    assert a.X.shape == (N, FUSION_DIM) == (N, 783)
    assert a.jit.shape == (N, JIT_DIM) == (N, 15)
    assert a.embeddings.shape == (N, EMBEDDING_DIM) == (N, 768)
    assert np.array_equal(a.X[:, :15], a.jit)
    assert np.array_equal(a.X[:, 15:], a.embeddings)
    st = a.stats()
    assert st["total"] == N and st["defect"] == 13 and st["normal"] == 27
    assert st["train"] == {"total": 28, "normal": 19, "defect": 9}
    assert st["val"]["total"] == 6 and st["test"]["total"] == 6
    assert a.ids_by_split["test"] == fusion_artifacts.split["test"]
    X_tr, y_tr = a.xy("train")
    assert X_tr.shape == (28, 783) and set(np.unique(y_tr).tolist()) == {0, 1}


def _rewrite_npz(path, **overrides):
    with np.load(path, allow_pickle=False) as d:
        payload = {k: d[k] for k in d.files}
    payload.update(overrides)
    np.savez(path, **payload)


def test_rejects_wrong_embedding_dim(fusion_artifacts):
    jit32, emb32, labels = _build_blocks(
        fusion_artifacts.ids, emb_dim=32, jit_dim=JIT_DIM
    )
    _rewrite_npz(
        fusion_artifacts.npz,
        codebert_embeddings=emb32,
        fusion_features=np.hstack([jit32, emb32]).astype(np.float32),
    )
    with pytest.raises(FusionDataError, match="768|维度"):
        load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)


def test_rejects_wrong_total_dim(fusion_artifacts):
    with np.load(fusion_artifacts.npz, allow_pickle=False) as d:
        bad = d["fusion_features"].copy()
    bad = bad[:, :100]
    _rewrite_npz(fusion_artifacts.npz, fusion_features=bad)
    with pytest.raises(FusionDataError, match="783|总维度"):
        load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)


def test_rejects_nan_inf(fusion_artifacts):
    with np.load(fusion_artifacts.npz, allow_pickle=False) as d:
        X = d["fusion_features"].copy()
        jit = d["jit_features"].copy()
    X[0, 0] = np.nan
    jit[0, 0] = np.nan
    _rewrite_npz(fusion_artifacts.npz, fusion_features=X, jit_features=jit)
    with pytest.raises(FusionDataError, match="NaN/Inf"):
        load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)


def test_rejects_duplicate_commit_id(fusion_artifacts):
    with np.load(fusion_artifacts.npz, allow_pickle=False) as d:
        ids = d["commit_ids"].copy()
    ids[1] = ids[0]
    _rewrite_npz(fusion_artifacts.npz, commit_ids=ids)
    with pytest.raises(FusionDataError, match="重复"):
        load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)


def test_rejects_missing_label(fusion_artifacts):
    with np.load(fusion_artifacts.npz, allow_pickle=False) as d:
        labels = d["labels"].copy()
    labels[0] = 2
    _rewrite_npz(fusion_artifacts.npz, labels=labels)
    with pytest.raises(FusionDataError, match="label"):
        load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)


def test_rejects_split_leakage(fusion_artifacts):
    bad_split = dict(fusion_artifacts.split)
    bad_split["test"] = list(bad_split["test"])
    bad_split["test"][0] = bad_split["train"][0]  # train/test 重叠
    p = fusion_artifacts.root / "leak_split.json"
    p.write_text(json.dumps(bad_split), encoding="utf-8")
    with pytest.raises(Exception, match="泄漏|重叠|不一致"):
        load_fusion_arrays(fusion_artifacts.npz, p)


def test_rejects_manifest_mismatch(fusion_artifacts):
    bad_split = dict(fusion_artifacts.split)
    bad_split["test"] = list(bad_split["test"][:-1])  # 少一个 id
    p = fusion_artifacts.root / "mismatch_split.json"
    p.write_text(json.dumps(bad_split), encoding="utf-8")
    with pytest.raises(FusionDataError, match="不一致"):
        load_fusion_arrays(fusion_artifacts.npz, p)


# ---------------------------------------------------------------
# 2. StandardScaler 只 fit train
# ---------------------------------------------------------------

def test_scaler_fit_train_only(fusion_artifacts):
    from sklearn.preprocessing import StandardScaler

    from app.fusion.fusion_trainer import make_lr_pipeline

    a = load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)
    X_train, y_train = a.xy("train")

    pipe = make_lr_pipeline(seed=42)
    pipe.fit(X_train, y_train)
    got_mean = pipe.named_steps["scaler"].mean_

    expect_mean = StandardScaler().fit(X_train).mean_
    np.testing.assert_allclose(got_mean, expect_mean, rtol=1e-10)

    # 若误在全量数据上 fit，均值必然不同（val/test 分布带标签偏移）
    all_mean = StandardScaler().fit(a.X).mean_
    assert not np.allclose(got_mean, all_mean)


# ---------------------------------------------------------------
# 3. 两个模型训练 + 保存 + 版本不覆盖
# ---------------------------------------------------------------

@pytest.fixture()
def trained(fusion_artifacts):
    from app.fusion.fusion_trainer import train_fusion_lr, train_fusion_xgb

    a = load_fusion_arrays(fusion_artifacts.npz, fusion_artifacts.split_json)
    lr = train_fusion_lr(
        a, models_dir=fusion_artifacts.models_dir, register_db=False
    )
    xgb = train_fusion_xgb(
        a, models_dir=fusion_artifacts.models_dir, register_db=False
    )
    return a, lr, xgb


def test_lr_trained_and_saved(trained, fusion_artifacts):
    a, lr, _ = trained
    for k in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"):
        assert isinstance(lr.metrics[k], float)
    cm = lr.metrics["confusion_matrix"]
    assert cm == [[int(x) for x in row] for row in cm]
    assert sum(sum(row) for row in cm) == N_TEST
    assert lr.version == "v1" and lr.train_samples == 28 and lr.test_samples == 6

    path = Path(lr.model_path)
    assert path.exists() and path.name == f"{FINAL_FUSION_LR_STEM}_v1.joblib"
    assert Path(lr.meta_path).exists()
    meta = json.loads(Path(lr.meta_path).read_text(encoding="utf-8"))
    assert meta["dimensions"]["fusion_dim"] == 783
    assert meta["params"]["logistic_regression"]["max_iter"] == 3000
    assert meta["params"]["logistic_regression"]["class_weight"] == "balanced"

    import joblib

    pipe = joblib.load(path)
    X_test, y_test = a.xy("test")
    p = pipe.predict_proba(X_test)[:, 1]
    assert p.shape == (6,) and ((p >= 0) & (p <= 1)).all()
    # 信号可分：正样本预测概率均值应高于负样本
    assert p[y_test == 1].mean() > p[y_test == 0].mean()


def test_xgb_trained_and_saved(trained):
    a, _, xgb = trained
    assert xgb.version == "v1"
    path = Path(xgb.model_path)
    assert path.exists() and path.name == f"{FINAL_FUSION_XGB_STEM}_v1.json"
    assert Path(xgb.meta_path).exists()
    assert xgb.params["xgboost"]["scale_pos_weight"] == round(19 / 9, 4)

    from xgboost import XGBClassifier

    model = XGBClassifier()
    model.load_model(str(path))
    X_test, y_test = a.xy("test")
    p = model.predict_proba(X_test)[:, 1]
    assert ((p >= 0) & (p <= 1)).all()
    assert model.n_features_in_ == FUSION_DIM


def test_version_no_overwrite(fusion_artifacts, trained):
    from app.fusion.fusion_trainer import train_fusion_lr, train_fusion_xgb

    a, lr1, xgb1 = trained
    lr1_path = Path(lr1.model_path)
    xgb1_path = Path(xgb1.model_path)
    lr1_size = lr1_path.stat().st_size

    lr2 = train_fusion_lr(
        a, models_dir=fusion_artifacts.models_dir, register_db=False
    )
    xgb2 = train_fusion_xgb(
        a, models_dir=fusion_artifacts.models_dir, register_db=False
    )
    assert lr2.version == "v2" and xgb2.version == "v2"
    assert Path(lr2.model_path).name == f"{FINAL_FUSION_LR_STEM}_v2.joblib"
    assert Path(xgb2.model_path).name == f"{FINAL_FUSION_XGB_STEM}_v2.json"
    # v1 文件原封不动
    assert lr1_path.exists() and lr1_path.stat().st_size == lr1_size
    assert xgb1_path.exists()


def test_db_version_takes_max(fusion_artifacts):
    from app.fusion.fusion_trainer import next_fusion_version

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            pass

        def fetchall(self):
            return [{"model_version": "v7"}]

    class _Conn:
        def cursor(self):
            return _Cur()

    v = next_fusion_version(
        FINAL_FUSION_LR_STEM, "joblib", FINAL_FUSION_LR_CODE,
        fusion_artifacts.models_dir, _Conn(),
    )
    assert v == 8


def test_register_model_info_fake_db(fusion_artifacts):
    from app.fusion.fusion_trainer import register_fusion_model_info

    captured = {}

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            captured["sql"] = sql
            captured["params"] = params
            self.lastrowid = 101

        def fetchall(self):
            return []

    class _Conn:
        def __init__(self):
            self.committed = False

        def cursor(self):
            return _Cur()

        def commit(self):
            self.committed = True

    conn = _Conn()
    metrics = {
        "accuracy": 0.8, "precision": 0.7, "recall": 0.7, "f1": 0.7,
        "roc_auc": 0.8, "pr_auc": 0.7,
    }
    mid = register_fusion_model_info(
        conn, model_name="Final Fusion-LR", model_code=FINAL_FUSION_LR_CODE,
        framework="scikit-learn", version="v1",
        file_path=fusion_artifacts.models_dir / "x.joblib",
        train_samples=28, metrics=metrics, description="t",
    )
    assert mid == 101 and conn.committed
    assert "INSERT INTO model_info" in captured["sql"]
    p = captured["params"]
    assert FINAL_FUSION_LR_CODE in p and FUSION_MODEL_TYPE in p


def test_experiment_json_written(fusion_artifacts):
    from app.fusion.fusion_trainer import run_final_fusion

    out = run_final_fusion(
        conn=None,
        npz_path=fusion_artifacts.npz,
        split_json=fusion_artifacts.split_json,
        models_dir=fusion_artifacts.models_dir,
        register_db=False,
        experiment_json=fusion_artifacts.experiment_json,
    )
    payload = json.loads(fusion_artifacts.experiment_json.read_text(encoding="utf-8"))
    assert payload["sample_statistics"]["total"] == N
    assert payload["split"]["random_seed"] == 42
    assert payload["feature_dimensions"]["fusion_dim"] == 783
    assert set(payload["models"].keys()) == {"fusion_lr", "fusion_xgboost"}
    for m in payload["models"].values():
        assert m["model_path"] and m["params"] and m["metrics"]["f1"] is not None
    assert isinstance(payload["runtime_seconds"], (int, float))
    assert Path(out["lr"].model_path).exists()


# ---------------------------------------------------------------
# 4. 七模型对比
# ---------------------------------------------------------------

def test_comparison_7_models(fusion_artifacts, trained):
    from app.fusion.fusion_comparison import build_final_fusion_comparison

    five = {
        "generated_time": "t",
        "split_strategy": "STRATIFIED_70_15_15",
        "random_seed": 42,
        "label_distribution": {},
        "same_unified_test_set": True,
        "test_commit_ids": [35, 36, 37, 38, 39, 40],
        "models": [
            {
                "model_name": f"old-{i}", "model_code": f"code-{i}",
                "model_version": "v1", "model_family": "X",
                "train_samples": 28, "val_samples": 6, "test_samples": 6,
                "metrics": {
                    "accuracy": 0.5, "precision": 0.4, "recall": 0.5,
                    "f1": 0.45, "roc_auc": 0.6, "pr_auc": 0.5,
                    "confusion_matrix": [[3, 1], [1, 1]],
                },
                "model_path": "x",
            }
            for i in range(5)
        ],
    }
    five_json = fusion_artifacts.root / "five.json"
    five_json.write_text(json.dumps(five), encoding="utf-8")
    cmp_json = fusion_artifacts.root / "cmp.json"
    cmp_csv = fusion_artifacts.root / "cmp.csv"

    _a, lr, xgb = trained
    payload = build_final_fusion_comparison(
        lr, xgb, five_model_json=five_json,
        json_path=cmp_json, csv_path=cmp_csv,
    )
    assert len(payload["models"]) == 7
    assert payload["same_unified_test_set"] is True
    assert payload["fusion_feature_dim"] == 783
    codes = [m["model_code"] for m in payload["models"]]
    assert codes[-2:] == [FINAL_FUSION_LR_CODE, FINAL_FUSION_XGB_CODE]
    assert not any("最佳" in n for n in json.dumps(payload, ensure_ascii=False))

    with open(cmp_csv, encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "model_name" and len(rows) == 8  # 表头 + 7 行


# ---------------------------------------------------------------
# 5. 离线推理
# ---------------------------------------------------------------

class _FixedProbaModel:
    """joblib 可 pickle 的鸭子模型：返回固定正类概率。"""

    def __init__(self, p):
        self.p = p

    def predict_proba(self, X):
        n = len(X)
        return np.tile([1 - self.p, self.p], (n, 1))


def _fake_sample(commit_id):
    from app.finetune.data_source import CommitSample

    return CommitSample(
        commit_id=commit_id, commit_hash=f"{commit_id:040x}", project_id=1,
        text="[COMMIT] x\n[FILE] a.py\n[DIFF] +code", label=-1,
        commit_time=None, label_source=None, diff_source="db",
        used_files=1, skipped_binary=0, skipped_path=0, truncated=False,
        text_chars=32,
    )


def _patch_inference(monkeypatch, module, *, jit_row=None, emb=None, stats_hit=True):
    from app.finetune.semantic_cache import EmbeddingBuildStats

    monkeypatch.setattr(
        module, "build_single_commit_text",
        lambda conn, cid: (_fake_sample(cid), {"id": cid}),
    )
    # fetch_single_jit 现按模型 meta 的 feature_version 取数，测试补收该参数
    monkeypatch.setattr(
        module, "fetch_single_jit", lambda conn, cid, *args, **kwargs: jit_row)
    if emb is None:
        emb = np.zeros((1, EMBEDDING_DIM), dtype=np.float32)

    def _fake_gen(samples, encoder=None, batch_size=None, expected_dim=768):
        return np.asarray(emb, dtype=np.float32).reshape(len(samples), -1), \
            EmbeddingBuildStats(
                total=len(samples),
                cache_hit=len(samples) if stats_hit else 0,
                cache_miss=0 if stats_hit else len(samples),
                generated=0 if stats_hit else len(samples),
                elapsed_time=0.01,
            )

    monkeypatch.setattr(module, "get_or_generate_embeddings", _fake_gen)


def test_predictor_real_models_prob_range(trained, fusion_artifacts, monkeypatch):
    from app.fusion import fusion_predictor as fp

    jit_pos, emb_pos, _ = _build_blocks([3])
    jit_neg, emb_neg, _ = _build_blocks([1])
    row = {name: 0.0 for name in FEATURE_NAMES}
    _patch_inference(monkeypatch, fp, jit_row=row, emb=emb_pos)

    # 完整推理链路（DB/Git/GPU 全部 monkeypatch）
    for kind in ("lr", "xgboost"):
        pred = fp.FusionPredictor(
            kind, models_dir=fusion_artifacts.models_dir
        ).predict_commit_id(3, conn=object())
        assert 0.0 <= pred.defect_probability <= 1.0
        assert abs(pred.defect_probability + pred.normal_probability - 1.0) < 1e-5
        assert pred.prediction_label in (0, 1)
        assert pred.risk_level in ("LOW", "MEDIUM", "HIGH")
        assert pred.fusion_dim == 783 and pred.jit_dim == 15 and pred.embedding_dim == 768
        assert pred.commit_id == 3 and pred.embedding_cache_hit is True

    # 信号可分：正样本概率严格高于负样本（直接走模型，不依赖 patch 顺序）
    x_pos = np.hstack([jit_pos[0], emb_pos[0]]).astype(np.float32).reshape(1, -1)
    x_neg = np.hstack([jit_neg[0], emb_neg[0]]).astype(np.float32).reshape(1, -1)
    for kind in ("lr", "xgboost"):
        predictor = fp.FusionPredictor(kind, models_dir=fusion_artifacts.models_dir)
        assert predictor._predict_proba(x_pos) > predictor._predict_proba(x_neg)


def test_predictor_latest_version_and_missing_dir(tmp_path):
    from app.fusion.fusion_predictor import FusionPredictor, FusionInferenceError

    with pytest.raises(FusionInferenceError, match="未找到"):
        FusionPredictor("lr", models_dir=tmp_path / "empty")
    d = tmp_path / "m"
    d.mkdir()
    (d / f"{FINAL_FUSION_LR_STEM}_v1.joblib").write_bytes(b"x")
    (d / f"{FINAL_FUSION_LR_STEM}_v3.joblib").write_bytes(b"x")
    (d / f"{FINAL_FUSION_XGB_STEM}_v2.json").write_text("{}", encoding="utf-8")
    assert FusionPredictor("lr", models_dir=d).model_path.name.endswith("_v3.joblib")
    assert FusionPredictor("xgboost", models_dir=d).model_path.name.endswith("_v2.json")


@pytest.mark.parametrize(
    "p,expected",
    [(0.0, "LOW"), (0.29, "LOW"), (0.30, "MEDIUM"),
     (0.5, "MEDIUM"), (0.69, "MEDIUM"), (0.70, "HIGH"), (1.0, "HIGH")],
)
def test_risk_level_boundaries(p, expected, fusion_artifacts, monkeypatch):
    import joblib

    from app.fusion import fusion_predictor as fp

    # v9 固定概率模型 → 版本扫描优先选中
    path = fusion_artifacts.models_dir / f"{FINAL_FUSION_LR_STEM}_v9.joblib"
    joblib.dump(_FixedProbaModel(p), path)
    row = {name: 0.0 for name in FEATURE_NAMES}
    _patch_inference(
        monkeypatch, fp, jit_row=row,
        emb=np.zeros((1, EMBEDDING_DIM), dtype=np.float32),
    )
    pred = fp.FusionPredictor(
        "lr", models_dir=fusion_artifacts.models_dir
    ).predict_commit_id(1, conn=object())
    assert pred.model_version == "v9"
    assert pred.risk_level == expected
    assert pred.defect_probability == round(p, 6)
    assert pred.prediction_label == (1 if p >= 0.5 else 0)


def test_predictor_missing_jit_raises(fusion_artifacts, monkeypatch):
    from app.fusion import fusion_predictor as fp

    _patch_inference(monkeypatch, fp, jit_row=None)
    # 需要一个可加载的模型文件
    import joblib

    joblib.dump(_FixedProbaModel(0.5),
                fusion_artifacts.models_dir / f"{FINAL_FUSION_LR_STEM}_v1.joblib")
    with pytest.raises(fp.FusionInferenceError, match="JIT"):
        fp.FusionPredictor(
            "lr", models_dir=fusion_artifacts.models_dir
        ).predict_commit_id(1, conn=object())


def test_predictor_nan_embedding_raises(fusion_artifacts, monkeypatch):
    from app.fusion import fusion_predictor as fp

    import joblib

    joblib.dump(_FixedProbaModel(0.5),
                fusion_artifacts.models_dir / f"{FINAL_FUSION_LR_STEM}_v1.joblib")
    row = {name: 0.0 for name in FEATURE_NAMES}
    bad = np.full((1, EMBEDDING_DIM), np.nan, dtype=np.float32)
    _patch_inference(monkeypatch, fp, jit_row=row, emb=bad)
    with pytest.raises(fp.FusionInferenceError, match="NaN|768|维度"):
        fp.FusionPredictor(
            "lr", models_dir=fusion_artifacts.models_dir
        ).predict_commit_id(1, conn=object())


def test_predictor_sanitizes_nonfinite_jit(fusion_artifacts, monkeypatch):
    from app.fusion import fusion_predictor as fp

    import joblib

    joblib.dump(_FixedProbaModel(0.4),
                fusion_artifacts.models_dir / f"{FINAL_FUSION_LR_STEM}_v1.joblib")
    row = {name: 0.0 for name in FEATURE_NAMES}
    row["la"] = float("inf")  # 训练侧构建口径同样归零
    _patch_inference(
        monkeypatch, fp, jit_row=row,
        emb=np.zeros((1, EMBEDDING_DIM), dtype=np.float32),
    )
    pred = fp.FusionPredictor(
        "lr", models_dir=fusion_artifacts.models_dir
    ).predict_commit_id(1, conn=object())
    assert pred.sanitized_jit_cells == 1
    assert pred.defect_probability == 0.4
