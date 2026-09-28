"""统一重训练 + Final Fusion 前置准备阶段测试。

覆盖任务书要求：
    标签审计 / 五模型同一 split / split 无泄漏 / CodeBERT 严格离线 /
    embedding=768 / JIT=15 / fusion=783 / NaN-Inf 检测 / 缺失特征处理 /
    模型版本不覆盖 / comparison 生成 / fusion_dataset 生成。

不依赖真实 475MB CodeBERT 权重、不访问网络、不写真实 MySQL：
    - 40 条合成样本走完整编排（产物全部落 tmp_path）；
    - embedding 用确定性可分伪矩阵替换（768 维）；
    - CodeBERT 微调端到端用 1 层 hidden=32 的极小 RoBERTa + 真实离线
      tokenizer，在 CPU 上验证编排（生产路径 force_gpu=True 强制 CUDA）。
"""

import csv
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.finetune.data_source import CommitSample
from app.finetune.finetune_config import (
    CODEBERT_LOCAL_DIR,
    SEMANTIC_DIM,
    TrainArgs,
)
from app.finetune.semantic_cache import EmbeddingBuildStats
from app.finetune.split_manifest import load_split_ids
from app.retrain.comparison import build_comparison, normalize_metrics
from app.retrain.final_split import (
    SplitLeakageError,
    assert_no_leakage,
    group_by_manifest,
    make_unified_split,
    save_final_split,
    write_final_dataset_json,
)
from app.retrain.fusion_dataset import FusionQualityError, build_fusion_dataset
from app.retrain.unified_data import (
    UnifiedDataError,
    audit_fresh_labels,
    build_unified_samples,
)
from app.retrain.retrain_config import EMBEDDING_DIM, FUSION_DIM, JIT_DIM
from app.retrain.retrain_xgboost import (
    RetrainError,
    XgbRetrainRecord,
    build_feature_matrix,
    next_xgb_version,
    run_all_xgboost,
)
from app.schemas.model_schema import FEATURE_GROUPS, FEATURE_NAMES


# ---------------------------------------------------------------
# 合成数据夹具
# ---------------------------------------------------------------

def _commit_sample(cid: int, label: int) -> CommitSample:
    text = ("DEFECT change buggy " if label == 1 else "normal change safe ") * 3
    return CommitSample(
        commit_id=cid, commit_hash=f"{cid:040x}", project_id=3,
        text=text, label=label, commit_time=None, label_source="MANUAL",
        diff_source="db", used_files=1, skipped_binary=0, skipped_path=0,
        truncated=False, text_chars=len(text),
    )


def _feature_row(cid: int, label: int, rng: np.random.Generator) -> dict:
    vec = rng.normal(0, 0.5, len(FEATURE_NAMES))
    vec[0] += 5.0 * label   # la ∈ CODE 组，注入可分信号
    vec[5] += 5.0 * label   # nf ∈ HISTORY 组，注入可分信号
    return {name: float(vec[i]) for i, name in enumerate(FEATURE_NAMES)}


@pytest.fixture
def universe_40():
    """40 条有效样本：13 defect / 27 normal，JIT 15 维含可分信号。"""
    rng = np.random.default_rng(2024)
    samples = []
    for i in range(1, 41):
        label = 1 if i % 3 == 0 else 0   # 13 正 / 27 负
        samples.append(_commit_sample(i, label))
    return samples


@pytest.fixture
def built_universe(universe_40):
    rng = np.random.default_rng(2024)
    rows = {}
    for cs in universe_40:
        rows[cs.commit_id] = _feature_row(cs.commit_id, cs.label, rng)
    unified, report = build_unified_samples(universe_40, rows)
    return unified, report, rows


@pytest.fixture
def artifacts(tmp_path, built_universe):
    """在 tmp_path 生成统一数据集 + 固化 split，返回全套路径与分组。"""
    unified, report, _ = built_universe
    split = make_unified_split(unified)
    dataset_json = tmp_path / "commit_dataset_final.json"
    split_json = tmp_path / "final_experiment_split.json"
    write_final_dataset_json(unified, report, dataset_json)
    manifest = save_final_split(
        unified, split, path=split_json, dataset_json=dataset_json
    )
    groups, manifest = group_by_manifest(unified, split_json)
    return SimpleNamespace(
        unified=unified, report=report, split=split, manifest=manifest,
        groups=groups, dataset_json=dataset_json, split_json=split_json,
        root=tmp_path,
    )


# ---------------------------------------------------------------
# 极小离线 RoBERTa + 真实 tokenizer（仅微调编排测试用）
# ---------------------------------------------------------------

@pytest.fixture(scope="module")
def tiny_codebert_dir(tmp_path_factory):
    from transformers import RobertaConfig, RobertaModel, RobertaTokenizerFast
    from tokenizers import Tokenizer
    from tokenizers.models import BPE
    from tokenizers.pre_tokenizers import ByteLevel
    from tokenizers.trainers import BpeTrainer

    d = tmp_path_factory.mktemp("tiny_codebert_final")
    cfg = RobertaConfig(
        vocab_size=512, hidden_size=32, num_hidden_layers=1,
        num_attention_heads=2, intermediate_size=64,
        max_position_embeddings=128, pad_token_id=1,
        bos_token_id=0, eos_token_id=2,
    )
    RobertaModel(cfg).save_pretrained(str(d))

    tok = Tokenizer(BPE(unk_token="<unk>"))
    tok.pre_tokenizer = ByteLevel(add_prefix_space=True)
    trainer = BpeTrainer(
        vocab_size=300,
        special_tokens=["<s>", "<pad>", "</s>", "<unk>", "<mask>"],
    )
    tok.train_from_iterator(
        ["normal change safe commit context line "] * 20
        + ["DEFECT change buggy error failure line "] * 20,
        trainer,
    )
    fast = RobertaTokenizerFast(
        tokenizer_object=tok, bos_token="<s>", eos_token="</s>",
        sep_token="</s>", cls_token="<s>", unk_token="<unk>",
        pad_token="<pad>", mask_token="<mask>",
    )
    fast.save_pretrained(str(d))
    # verify_local_model 硬性校验词表文件存在（真实加载走 tokenizer.json）
    (d / "vocab.json").write_text('{"<s>": 0}', encoding="utf-8")
    (d / "merges.txt").write_text("#version: 0.2\n", encoding="utf-8")
    return d


def _signal_embeddings(dim: int = EMBEDDING_DIM, seed: int = 7):
    """标签可分的确定性伪 embedding（替换真实 GPU 提取）。

    形状固定为捕获的 dim（忽略调用方 expected_dim），便于维度异常测试。
    """

    def _gen(samples, encoder=None, batch_size=None, expected_dim=None):
        rng = np.random.default_rng(seed)
        x = rng.normal(0, 0.1, (len(samples), dim)).astype(np.float32)
        for i, s in enumerate(samples):
            x[i, 0] += 3.0 if s.label == 1 else -3.0
        stats = EmbeddingBuildStats(
            total=len(samples), cache_hit=len(samples), cache_miss=0,
            generated=0, elapsed_time=0.01,
        )
        return x, stats

    return _gen


# ---------------------------------------------------------------
# 1. 标签审计
# ---------------------------------------------------------------

class _AuditCursor:
    def __init__(self, conn):
        self.conn = conn
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        s = " ".join(sql.split())
        if "SUM(defect_label = 0)" in s:
            self._rows = [self.conn.overall]
        elif "GROUP BY label_source" in s:
            self._rows = self.conn.cross_rows
        else:
            raise AssertionError(f"unexpected audit SQL: {s[:80]}")

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _AuditConn:
    def __init__(self):
        self.overall = {
            "total": 500, "deleted": 0,
            "label_0": 44, "label_1": 20, "label_null": 436,
        }
        self.cross_rows = [
            {"label_source": "MANUAL", "defect_label": "0", "cnt": 44},
            {"label_source": "MANUAL", "defect_label": "1", "cnt": 20},
            {"label_source": "NULL", "defect_label": "NULL", "cnt": 436},
        ]

    def cursor(self):
        return _AuditCursor(self)

    def close(self):
        pass


def test_label_audit_counts_and_new_paths(tmp_path):
    report = audit_fresh_labels(
        _AuditConn(),
        json_path=tmp_path / "final_label_audit.json",
        csv_path=tmp_path / "final_label_audit.csv",
    )
    o = report["overall"]
    assert o["total_rows"] == 500
    assert o["defect_label_0"] == 44
    assert o["defect_label_1"] == 20
    assert o["defect_label_null"] == 436
    by = report["by_label_source"]
    assert by["MANUAL"]["label_0"] == 44
    assert by["MANUAL"]["label_1"] == 20
    assert by["NULL"]["label_null"] == 436
    assert (tmp_path / "final_label_audit.json").exists()
    rows = list(csv.reader(open(tmp_path / "final_label_audit.csv", encoding="utf-8-sig")))
    assert rows[0] == ["label_source", "defect_label", "count"]
    assert len(rows) == 4
    # 旧审计文件不应被触碰
    assert not (tmp_path / "label_audit.json").exists()


# ---------------------------------------------------------------
# 2. 统一样本装配 / 缺失处理 / 重复 / NaN-Inf
# ---------------------------------------------------------------

def test_unified_samples_basic(built_universe):
    unified, report, _ = built_universe
    assert report.total_labeled == 40
    assert report.valid_samples == 40
    assert report.positive == 13 and report.negative == 27
    assert report.as_dict()["filtered_count"] == 0
    assert all(s.jit.shape == (JIT_DIM,) for s in unified)
    assert [s.commit_id for s in unified] == list(range(1, 41))
    assert report.label_sources == {"MANUAL": 40}


def test_missing_jit_feature_is_filtered(universe_40):
    rng = np.random.default_rng(1)
    rows = {cs.commit_id: _feature_row(cs.commit_id, cs.label, rng)
            for cs in universe_40}
    del rows[7]
    unified, report = build_unified_samples(universe_40, rows)
    assert report.valid_samples == 39
    assert report.missing_jit == [7]
    assert report.as_dict()["missing_jit_feature_count"] == 1
    assert all(s.commit_id != 7 for s in unified)


def test_empty_text_is_filtered(universe_40):
    rng = np.random.default_rng(1)
    rows = {cs.commit_id: _feature_row(cs.commit_id, cs.label, rng)
            for cs in universe_40}
    universe_40[0].text = "   "
    unified, report = build_unified_samples(universe_40, rows)
    assert report.empty_text == [1]
    assert report.valid_samples == 39


def test_duplicate_commit_id_raises(universe_40):
    rng = np.random.default_rng(1)
    rows = {cs.commit_id: _feature_row(cs.commit_id, cs.label, rng)
            for cs in universe_40}
    dup = _commit_sample(universe_40[0].commit_id, label=0)
    with pytest.raises(UnifiedDataError, match="重复"):
        build_unified_samples(universe_40 + [dup], {**rows, dup.commit_id: rows[dup.commit_id]})


def test_nan_inf_jit_sanitized_and_counted(universe_40):
    rng = np.random.default_rng(1)
    rows = {cs.commit_id: _feature_row(cs.commit_id, cs.label, rng)
            for cs in universe_40}
    rows[1]["la"] = float("inf")
    rows[2]["nf"] = float("nan")
    unified, report = build_unified_samples(universe_40, rows)
    assert report.sanitized_jit_cells == 2
    target1 = next(s for s in unified if s.commit_id == 1)
    assert np.isfinite(target1.jit).all()


def test_feature_matrix_rejects_non_finite(built_universe):
    unified, _, _ = built_universe
    unified[0].jit[3] = np.inf
    with pytest.raises(RetrainError, match="NaN/Inf"):
        build_feature_matrix(unified)


# ---------------------------------------------------------------
# 3. 固化 split / 泄漏校验 / 确定性
# ---------------------------------------------------------------

def test_split_manifest_schema_and_distribution(artifacts):
    m = artifacts.manifest
    assert m["strategy"] == "STRATIFIED_70_15_15"
    assert m["random_seed"] == 42
    assert len(m["train"]) == 28 and len(m["val"]) == 6 and len(m["test"]) == 6
    # load_split_ids 直接兼容
    ids = load_split_ids(artifacts.split_json)
    assert set(ids) == {"train", "val", "test"}
    for part in ("train", "val", "test"):
        d = m["label_distribution"][part]
        assert d["normal"] >= 1 and d["defect"] >= 1
        assert d["total"] == d["normal"] + d["defect"]


def test_split_deterministic_same_seed(built_universe):
    unified, _, _ = built_universe
    a = make_unified_split(unified, seed=42)
    b = make_unified_split(unified, seed=42)
    for part in ("train", "val", "test"):
        assert [s.commit_id for s in getattr(a, part)] == [
            s.commit_id for s in getattr(b, part)
        ]


def test_no_leakage_pass_and_failures():
    ids = {"train": [1, 2], "val": [3], "test": [4]}
    assert_no_leakage(ids, [1, 2, 3, 4])  # 不抛
    with pytest.raises(SplitLeakageError, match="重叠"):
        assert_no_leakage(
            {"train": [1, 2], "val": [2], "test": [3]}, [1, 2, 3]
        )
    with pytest.raises(SplitLeakageError, match="覆盖"):
        assert_no_leakage(
            {"train": [1], "val": [2], "test": [3]}, [1, 2, 3, 4]
        )
    with pytest.raises(SplitLeakageError, match="覆盖"):
        assert_no_leakage(
            {"train": [1, 2], "val": [3], "test": [4, 5]}, [1, 2, 3, 4]
        )


def test_final_dataset_json_roundtrip(artifacts):
    from app.finetune.data_source import load_dataset_json

    samples = load_dataset_json(artifacts.dataset_json)
    assert len(samples) == 40
    assert {s.commit_id for s in samples} == set(range(1, 41))


# ---------------------------------------------------------------
# 4. 五模型必须消费同一 split
# ---------------------------------------------------------------

def test_all_models_consume_same_split(artifacts):
    from app.finetune.semantic_baseline import load_grouped_samples

    # CodeBERT 链路（Semantic LR / Fine-tuning 共用入口）
    cb_groups = load_grouped_samples(
        artifacts.dataset_json, artifacts.split_json
    )
    for part in ("train", "val", "test"):
        cb_ids = sorted(s.commit_id for s in cb_groups[part])
        jit_ids = sorted(s.commit_id for s in artifacts.groups[part])
        assert cb_ids == jit_ids == sorted(artifacts.manifest[part])


# ---------------------------------------------------------------
# 5. XGBoost 三组：同一 split + 指标 + 版本不覆盖
# ---------------------------------------------------------------

def test_xgboost_three_groups_retrain(artifacts):
    models_dir = artifacts.root / "models"
    detail = artifacts.root / "xgb_detail.json"
    records = run_all_xgboost(
        artifacts.groups, conn=None, models_dir=models_dir,
        register_db=False, detail_json=detail,
    )
    assert [r.model_code for r in records] == [
        "xgboost-code", "xgboost-history", "xgboost-fusion"
    ]
    for r in records:
        assert r.version == "v1"
        assert r.train_samples == 28 and r.val_samples == 6 and r.test_samples == 6
        for k in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"):
            assert isinstance(r.metrics[k], float)
        cm = r.metrics["confusion_matrix"]
        assert len(cm) == 2 and all(len(row) == 2 for row in cm)
        assert Path(r.model_path).exists()
    assert detail.exists()


def test_xgboost_version_no_overwrite(artifacts, monkeypatch):
    models_dir = artifacts.root / "models"
    models_dir.mkdir(exist_ok=True)
    # 文件口径预置 v99，DB 口径预置 v123
    (models_dir / "xgboost-code_v99.json").write_text("{}", encoding="utf-8")

    class _Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            pass

        def fetchall(self):
            return [{"model_version": "v123"}]

    class _Conn:
        def cursor(self):
            return _Cur()

    assert next_xgb_version("xgboost-code", models_dir, _Conn()) == 124
    assert next_xgb_version("xgboost-code", models_dir, None) == 100

    # 重训自动递增版本，绝不覆盖旧文件
    records = run_all_xgboost(
        artifacts.groups, conn=None, models_dir=models_dir,
        register_db=False,
        detail_json=artifacts.root / "xgb_detail2.json",
    )
    assert records[0].version == "v100"
    old_size = (models_dir / "xgboost-code_v99.json").stat().st_size

    # 竞态兜底：若计算出的目标路径已存在，直接拒绝覆盖
    import app.retrain.retrain_xgboost as rx

    monkeypatch.setattr(rx, "next_xgb_version", lambda *a, **k: 100)
    with pytest.raises(RetrainError, match="拒绝覆盖"):
        rx.train_one_group(
            display_name="XGBoost-Code", model_code="xgboost-code",
            feature_group="CODE", groups=artifacts.groups, conn=None,
            models_dir=models_dir, persist=True, register_db=False,
        )
    # 旧占位文件未被改动
    assert (models_dir / "xgboost-code_v99.json").stat().st_size == old_size


# ---------------------------------------------------------------
# 6. CodeBERT 严格离线 + 微调编排（tiny 模型 CPU 端到端）
# ---------------------------------------------------------------

def test_offline_environment_and_local_model_present():
    import os

    from app.finetune.model import verify_local_model

    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert os.environ.get("TRANSFORMERS_OFFLINE") == "1"
    local_dir = verify_local_model()  # models/codebert-base 必需文件齐全
    assert Path(local_dir).resolve() == Path(CODEBERT_LOCAL_DIR).resolve()


def test_finetune_retrain_orchestration_tiny_cpu(
    artifacts, tiny_codebert_dir, monkeypatch
):
    from app.retrain import retrain_codebert

    best_dir = artifacts.root / "ckpt" / "best"
    last_dir = artifacts.root / "ckpt" / "last"
    metrics_json = artifacts.root / "ft_metrics.json"
    predictions_csv = artifacts.root / "ft_pred.csv"
    args = TrainArgs(
        epochs=2, learning_rate=1e-3, batch_size=4, grad_accum_steps=1,
        warmup_ratio=0.0, weight_decay=0.0, max_length=16, seed=42,
        use_amp=False, early_stopping=False, patience=2,
    )
    result = retrain_codebert.run_finetune_retrain(
        artifacts.groups,
        conn=None,
        best_dir=best_dir,
        last_dir=last_dir,
        metrics_json=metrics_json,
        predictions_csv=predictions_csv,
        args=args,
        force_gpu=False,
        model_dir=str(tiny_codebert_dir),
        persist=True,
        register_db=False,
    )
    # 保留 trainer 全部机制：编排强制启用 early stopping
    assert result["train_args"]["early_stopping"] is True
    assert result["best_epoch"] in (1, 2)
    assert (best_dir / "model.pt").exists()
    assert (last_dir / "model.pt").exists()
    # checkpoint 记录的 base 模型为本地离线目录
    head_cfg = json.loads((best_dir / "head_config.json").read_text(encoding="utf-8"))
    assert Path(head_cfg["base_model_dir"]).resolve() == tiny_codebert_dir.resolve()

    metrics = result["metrics"]
    assert metrics["support"] == 6
    for k in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"):
        assert isinstance(metrics[k], float)
    assert set(metrics["confusion_matrix"]) == {"tn", "fp", "fn", "tp"}
    assert metrics_json.exists()
    pred_rows = list(csv.reader(open(predictions_csv, encoding="utf-8")))
    assert pred_rows[0] == [
        "commit_id", "true_label", "predicted_label", "defect_probability"
    ]
    assert len(pred_rows) == 7

    # 旧 checkpoint 目录未被触碰，新目录重复训练直接拒绝
    assert not (artifacts.root / "codebert_defect_best").exists()
    with pytest.raises(retrain_codebert.CodebertRetrainError, match="拒绝覆盖"):
        retrain_codebert.run_finetune_retrain(
            artifacts.groups, conn=None, best_dir=best_dir, last_dir=last_dir,
            metrics_json=metrics_json, predictions_csv=predictions_csv,
            args=args, force_gpu=False, model_dir=str(tiny_codebert_dir),
            persist=True, register_db=False,
        )


# ---------------------------------------------------------------
# 7. Semantic LR：统一 split + 新版本号
# ---------------------------------------------------------------

def test_semantic_lr_retrain_uses_unified_split(artifacts, monkeypatch):
    from app.finetune import semantic_baseline

    monkeypatch.setattr(
        semantic_baseline, "get_or_generate_embeddings",
        _signal_embeddings(EMBEDDING_DIM),
    )
    models_dir = artifacts.root / "models_sem"
    models_dir.mkdir()
    # 预置 v1 占位 → 新版本必须为 v2 且不覆盖
    (models_dir / "codebert-semantic-lr_v1.joblib").write_bytes(b"placeholder")

    from app.retrain import retrain_codebert

    ft_metrics = artifacts.root / "ft_metrics_for_compare.json"
    ft_metrics.write_text(json.dumps({
        "accuracy": 0.5, "precision": 0.5, "recall": 0.5, "f1": 0.5,
        "roc_auc": 0.5, "pr_auc": 0.5, "support": 6,
        "confusion_matrix": {"tn": 3, "fp": 1, "fn": 1, "tp": 1},
    }), encoding="utf-8")

    out = retrain_codebert.run_semantic_lr_retrain(
        conn=None,
        register_db=False,
        dataset_json=artifacts.dataset_json,
        split_json=artifacts.split_json,
        models_dir=models_dir,
        experiment_json=artifacts.root / "sem.json",
        experiment_csv=artifacts.root / "sem.csv",
        comparison_json=artifacts.root / "sem_cmp.json",
        finetune_metrics_json=ft_metrics,
    )
    assert out["version"] == "v2"
    assert Path(out["model_path"]).name == "codebert-semantic-lr_v2.joblib"
    assert Path(out["model_path"]).exists()
    assert (artifacts.root / "sem.json").exists()
    assert (artifacts.root / "sem.csv").exists()
    assert (artifacts.root / "sem_cmp.json").exists()
    # v1 占位文件原样保留
    assert (models_dir / "codebert-semantic-lr_v1.joblib").read_bytes() == b"placeholder"
    # 消费的 split 与统一 manifest 完全一致
    for part in ("train", "val", "test"):
        assert sorted(out["groups"][part]) == sorted(artifacts.manifest[part])
    for k in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"):
        assert isinstance(out["metrics"][k], float)


# ---------------------------------------------------------------
# 8. 五模型 comparison 文件
# ---------------------------------------------------------------

def _xgb_record(display, code, version, test_n=6):
    # CM 合计 6（normal=5: TN4/FP1；defect=1: FN1/TP0）
    return XgbRetrainRecord(
        display_name=display, model_code=code,
        feature_group=code.split("-")[1].upper(), version=version,
        metrics={
            "accuracy": 0.8, "precision": 0.75, "recall": 0.7, "f1": 0.72,
            "roc_auc": 0.8, "pr_auc": 0.7,
            "confusion_matrix": [[4, 1], [1, 0]],
        },
        model_path=f"models/{code}_{version}.json",
        train_samples=28, val_samples=6, test_samples=test_n,
        scale_pos_weight=2.0, train_time_ms=10,
    )


def test_comparison_json_and_csv(artifacts):
    xgb_records = [
        _xgb_record("XGBoost-Code", "xgboost-code", "v4"),
        _xgb_record("XGBoost-History", "xgboost-history", "v4"),
        _xgb_record("XGBoost-Fusion", "xgboost-fusion", "v4"),
    ]
    semantic_result = {
        "model_name": "CodeBERT Semantic LogisticRegression",
        "model_code": "CODEBERT_SEMANTIC_LR",
        "version": "v2",
        "metrics": normalize_metrics({
            "accuracy": 0.8, "precision": 0.7, "recall": 0.7, "f1": 0.7,
            "roc_auc": 0.75, "pr_auc": 0.6,
            "confusion_matrix": {"tn": 3, "fp": 1, "fn": 1, "tp": 1},
        }),
        "model_path": "models/codebert-semantic-lr_v2.joblib",
        "groups": {p: artifacts.manifest[p] for p in ("train", "val", "test")},
    }
    finetune_result = {
        "model_name": "CodeBERT Fine-tuning",
        "model_code": "CODEBERT_FINETUNE",
        "version": "v1",
        "train_count": 28, "val_count": 6, "test_count": 6,
        "metrics": normalize_metrics({
            "accuracy": 0.7, "precision": 0.6, "recall": 0.8, "f1": 0.69,
            "roc_auc": 0.7, "pr_auc": 0.65,
            "confusion_matrix": {"tn": 3, "fp": 1, "fn": 0, "tp": 2},
        }),
        "best_checkpoint_dir": "checkpoints/codebert_defect_final_best",
    }

    jpath = artifacts.root / "retrained_model_comparison.json"
    cpath = artifacts.root / "retrained_model_comparison.csv"
    payload = build_comparison(
        xgb_records=xgb_records,
        semantic_result=semantic_result,
        finetune_result=finetune_result,
        manifest=artifacts.manifest,
        json_path=jpath,
        csv_path=cpath,
    )
    assert payload["same_unified_test_set"] is True
    assert [m["model_code"] for m in payload["models"]] == [
        "xgboost-code", "xgboost-history", "xgboost-fusion",
        "CODEBERT_SEMANTIC_LR", "CODEBERT_FINETUNE",
    ]
    for m in payload["models"]:
        assert m["metrics"]["confusion_matrix"][0][0] >= 0
    assert payload["old_vs_new"]["xgboost-code"]["comparability"] == (
        "test_sets_differ_TIME_BASED_vs_STRATIFIED"
    )
    assert payload["old_vs_new"]["codebert_finetuning"]["comparability"] == (
        "same_test_set_identical_split_seed42"
    )
    rows = list(csv.reader(open(cpath, encoding="utf-8-sig")))
    assert len(rows) == 6  # 表头 + 5 模型


# ---------------------------------------------------------------
# 9. 783 维 fusion dataset + 质检
# ---------------------------------------------------------------

def test_fusion_dataset_783(artifacts, monkeypatch):
    from app.retrain import fusion_dataset

    monkeypatch.setattr(
        fusion_dataset, "get_or_generate_embeddings",
        _signal_embeddings(EMBEDDING_DIM),
    )
    npz_path = artifacts.root / "fusion" / "fusion_dataset.npz"
    report_path = artifacts.root / "fusion_dataset_report.json"
    report = build_fusion_dataset(
        artifacts.unified,
        build_report=artifacts.report,
        split_json=artifacts.split_json,
        npz_path=npz_path,
        report_path=report_path,
    )
    assert report["total_samples"] == 40
    assert report["normal"] == 27 and report["defect"] == 13
    d = report["dimensions"]
    assert d["jit_dim"] == JIT_DIM == 15
    assert d["embedding_dim"] == EMBEDDING_DIM == 768
    assert d["total_dim"] == FUSION_DIM == 783
    assert d["total_dim_is_783"] is True
    sc = report["split_counts"]
    assert (sc["train"]["total"], sc["val"]["total"], sc["test"]["total"]) == (28, 6, 6)
    q = report["quality_checks"]
    assert q["passed"] is True
    assert q["nan_inf_feature_cells"] == 0
    assert q["duplicate_commit_ids"] == 0
    assert q["leakage"]["train_test_intersection"] == 0
    assert q["leakage"]["union_covers_universe"] is True

    data = np.load(npz_path, allow_pickle=False)
    assert data["jit_features"].shape == (40, 15)
    assert data["codebert_embeddings"].shape == (40, 768)
    assert data["fusion_features"].shape == (40, 783)
    assert data["commit_ids"].shape == (40,)
    assert set(data["split"].tolist()) == {"train", "val", "test"}
    # 拼接顺序：前 15 列 == JIT，后 768 列 == embedding
    np.testing.assert_allclose(data["fusion_features"][:, :15], data["jit_features"])
    np.testing.assert_allclose(
        data["fusion_features"][:, 15:], data["codebert_embeddings"]
    )
    assert len(data["jit_feature_names"]) == 15
    assert report_path.exists()


def test_fusion_rejects_bad_embeddings(artifacts, monkeypatch):
    from app.retrain import fusion_dataset

    def _bad(samples, encoder=None, batch_size=None, expected_dim=EMBEDDING_DIM):
        x = np.ones((len(samples), expected_dim), dtype=np.float32)
        x[0, 3] = np.nan
        return x, EmbeddingBuildStats(total=len(samples))

    monkeypatch.setattr(fusion_dataset, "get_or_generate_embeddings", _bad)
    with pytest.raises(FusionQualityError, match="NaN/Inf"):
        build_fusion_dataset(
            artifacts.unified,
            split_json=artifacts.split_json,
            npz_path=artifacts.root / "bad.npz",
            report_path=artifacts.root / "bad.json",
        )


def test_fusion_rejects_wrong_dim(artifacts, monkeypatch):
    from app.retrain import fusion_dataset

    monkeypatch.setattr(
        fusion_dataset, "get_or_generate_embeddings",
        _signal_embeddings(32),
    )
    with pytest.raises(FusionQualityError, match="维度异常"):
        build_fusion_dataset(
            artifacts.unified,
            split_json=artifacts.split_json,
            npz_path=artifacts.root / "dim.npz",
            report_path=artifacts.root / "dim.json",
        )


def test_fusion_rejects_zero_embedding_rows(artifacts, monkeypatch):
    from app.retrain import fusion_dataset

    def _zero(samples, encoder=None, batch_size=None, expected_dim=EMBEDDING_DIM):
        x = np.ones((len(samples), expected_dim), dtype=np.float32)
        x[2] = 0.0
        return x, EmbeddingBuildStats(total=len(samples))

    monkeypatch.setattr(fusion_dataset, "get_or_generate_embeddings", _zero)
    with pytest.raises(FusionQualityError, match="全零 embedding"):
        build_fusion_dataset(
            artifacts.unified,
            split_json=artifacts.split_json,
            npz_path=artifacts.root / "zero.npz",
            report_path=artifacts.root / "zero.json",
        )
