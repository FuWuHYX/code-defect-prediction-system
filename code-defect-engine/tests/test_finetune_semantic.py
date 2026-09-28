"""CodeBERT Semantic Baseline / multi-seed / 标签工具 / trainer 增强的单元测试。

覆盖任务书 20 项：冻结参数无梯度、768 维、缓存 hit/miss/损坏重建、
LR 训练、Scaler 只 fit train、test 不参与训练、指标、单类别保护、
版本不覆盖、model_info 写入、实验 json/csv、multi-seed 统计、
标签审计、候选导出、MANUAL/DATASET 保护、early stopping、train P/R/F1。

不依赖 475MB 真实权重 / 不访问网络：冻结相关测试用随机极小 RoBERTa，
embedding 提取处用确定性伪矩阵替换；DB 用假连接，绝不产生脏行。
"""

import csv
import json
from pathlib import Path

import numpy as np
import pytest
import torch
from torch.utils.data import DataLoader

from app.core.config import settings
from app.finetune import semantic_baseline as sb
from app.finetune import multiseed as ms
from app.finetune.data_source import CommitSample
from app.finetune.finetune_config import SEMANTIC_DIM, TrainArgs
from app.finetune.label_tools import (
    LabelProtectionError,
    assert_no_protected_labels,
    audit_labels,
    export_labeling_candidates,
)
from app.finetune.metrics import compute_classification_metrics
from app.finetune.model import CodeBertForDefectPrediction
from app.finetune.semantic_cache import (
    EmbeddingBuildStats,
    freeze_encoder,
    get_or_generate_embeddings,
    load_valid_embedding,
    save_embedding,
)
from app.finetune.torch_dataset import CommitTorchDataset
from app.finetune.trainer import EarlyStopping, train_model


# ---------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------

@pytest.fixture(scope="module")
def tiny_model_dir(tmp_path_factory):
    from transformers import RobertaConfig, RobertaModel

    d = tmp_path_factory.mktemp("tiny_codebert_sem")
    cfg = RobertaConfig(
        vocab_size=100, hidden_size=32, num_hidden_layers=1,
        num_attention_heads=2, intermediate_size=64,
        max_position_embeddings=128, pad_token_id=0,
    )
    RobertaModel(cfg).save_pretrained(str(d))
    # verify_local_model 要求存在的占位分词器文件
    (d / "vocab.json").write_text('{"<s>": 0}', encoding="utf-8")
    (d / "merges.txt").write_text("#version: 0.2\n", encoding="utf-8")
    return d


class FakeListTokenizer:
    """同时支持批量（list）与单条（str）调用的假分词器。"""

    def __init__(self, max_length=16):
        self.max_length = max_length

    def __call__(self, text, truncation=True, padding=True,
                 max_length=None, return_tensors=None):
        length = max_length or self.max_length
        texts = text if isinstance(text, list) else [text]
        batch_ids, batch_att = [], []
        for t in texts:
            ids = [1]
            for ch in t:
                if len(ids) >= length - 1:
                    break
                ids.append(ord(ch) % 90 + 5)
            att = [1] * len(ids)
            if len(ids) < length:
                pad = length - len(ids)
                ids += [0] * pad
                att += [0] * pad
            batch_ids.append(ids)
            batch_att.append(att)
        return {
            "input_ids": torch.tensor(batch_ids),
            "attention_mask": torch.tensor(batch_att),
        }

    def save_pretrained(self, path):
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        (path / "tokenizer.placeholder").write_text("fake", encoding="utf-8")


def _sample(i, label=0, text=None, h=None):
    return CommitSample(
        commit_id=i, commit_hash=h or f"abcdef{i:02d}", project_id=1,
        text=text or f"commit number {i} content " * 3,
        label=label, commit_time=None, label_source="MANUAL", diff_source="git",
        used_files=1, skipped_binary=0, skipped_path=0,
        truncated=False, text_chars=20,
    )


class FakeEncoder:
    """假冻结编码器：按标签可分的确定性 768 维向量（便于 LR 学到信号）。"""

    def __init__(self, dim=SEMANTIC_DIM, seed=0):
        self.dim = dim
        self.rng = np.random.default_rng(seed)

    def encode(self, texts, batch_size=None):
        n = len(texts)
        x = self.rng.normal(0, 0.1, (n, self.dim)).astype(np.float32)
        # 偶数文本代表 defect，注入强信号
        for i, t in enumerate(texts):
            x[i, 0] += 2.0 if "DEFECT" in t else -2.0
        return x


def _signal_embeddings(samples, encoder=None, batch_size=None,
                       expected_dim=SEMANTIC_DIM):
    """标签可分的确定性伪 embedding（替换真实 GPU 提取，保证测试可重复）。"""
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.1, (len(samples), expected_dim)).astype(np.float32)
    for i, s in enumerate(samples):
        x[i, 0] += 2.0 if s.label == 1 else -2.0
    stats = EmbeddingBuildStats(
        total=len(samples), cache_hit=0, cache_miss=len(samples),
        generated=len(samples), elapsed_time=0.01,
    )
    return x, stats


# 模块级 Pipeline.fit 间谍（局部闭包无法被 joblib pickle）
from sklearn.pipeline import Pipeline  # noqa: E402

_ORIG_PIPELINE_FIT = Pipeline.fit
CAPTURED_FITS = []


def _capturing_pipeline_fit(self, X, y, **kwargs):
    CAPTURED_FITS.append((int(np.asarray(X).shape[0]), np.asarray(y).copy()))
    return _ORIG_PIPELINE_FIT(self, X, y, **kwargs)


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.lastrowid = None
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        s = " ".join(sql.split())
        if s.startswith("SELECT model_version"):
            self._rows = self.conn.db_versions
            return
        if s.startswith("INSERT INTO model_info"):
            self.conn.inserts.append(params)
            self.lastrowid = 900 + len(self.conn.inserts)
            self._rows = []
            return
        if "SUM(defect_label = 0)" in s:
            self._rows = [self.conn.overall]
            return
        if "GROUP BY label_source" in s:
            self._rows = self.conn.cross_rows
            return
        if "FROM commit_info" in s and "defect_label IS NULL" in s:
            self._rows = self.conn.candidate_rows
            return
        if "FROM commit_file" in s:
            self._rows = self.conn.file_rows
            return
        if "FROM commit_info" in s:
            self._rows = self.conn.labeled_rows
            return
        raise AssertionError(f"unexpected SQL in fake cursor: {s[:80]}")

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeConn:
    def __init__(self, *, overall=None, cross_rows=None, candidate_rows=None,
                 file_rows=None, labeled_rows=None, db_versions=None):
        self.overall = overall or {}
        self.cross_rows = cross_rows or []
        self.candidate_rows = candidate_rows or []
        self.file_rows = file_rows or []
        self.labeled_rows = labeled_rows or []
        self.db_versions = db_versions or []
        self.inserts = []
        self.commits = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


# ---------------------------------------------------------------
# 1. 冻结参数不参与梯度
# ---------------------------------------------------------------

def test_frozen_encoder_params_no_grad(tiny_model_dir, tmp_path):
    from transformers import RobertaModel

    from app.semantic.codebert_encoder import CodeBertEncoder
    from app.finetune.semantic_cache import freeze_encoder

    encoder = CodeBertEncoder(
        model_name=str(tiny_model_dir), cache_dir=str(tmp_path), max_length=16
    )
    encoder._model = RobertaModel.from_pretrained(str(tiny_model_dir), local_files_only=True)
    encoder._tokenizer = FakeListTokenizer(16)
    encoder._torch = torch
    encoder._device = torch.device("cpu")
    encoder._hidden_size = 32

    freeze_encoder(encoder)

    assert encoder._model.training is False
    for p in encoder._model.parameters():
        assert p.requires_grad is False
        assert p.grad is None

    out = encoder.encode(["defect change one", "normal change two"])
    assert out.shape == (2, 32)
    assert out.dtype == np.float32
    for p in encoder._model.parameters():
        assert p.grad is None  # 前向后仍无梯度累积


# ---------------------------------------------------------------
# 2-5. 缓存 hit / miss / 维度 / 损坏重建
# ---------------------------------------------------------------

def test_cache_hit_returns_vector(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(tmp_path / "emb"))
    sample = _sample(1, label=1)
    vec = np.random.default_rng(1).normal(0, 1, SEMANTIC_DIM).astype(np.float32)
    path = save_embedding(sample, vec)
    assert path.exists()
    got = load_valid_embedding(sample, expected_dim=SEMANTIC_DIM)
    assert got is not None
    assert got.shape == (SEMANTIC_DIM,)
    np.testing.assert_allclose(got, vec, rtol=1e-6)


def test_cache_miss_returns_none(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(tmp_path / "emb"))
    assert load_valid_embedding(_sample(2)) is None


def test_cache_wrong_dim_treated_corrupt(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(tmp_path / "emb"))
    sample = _sample(3, label=0)
    save_embedding(sample, np.ones(SEMANTIC_DIM, dtype=np.float32))
    # 期望 768：合法
    assert load_valid_embedding(sample, expected_dim=SEMANTIC_DIM) is not None
    # 期望 32：维度不符 -> 判损坏并删除
    assert load_valid_embedding(sample, expected_dim=32) is None
    from app.finetune.semantic_cache import cache_file
    assert not cache_file(sample.commit_id, sample.commit_hash).exists()


def test_cache_garbage_file_rebuilt(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(tmp_path / "emb"))
    sample = _sample(4, label=1)
    path = save_embedding(sample, np.zeros(SEMANTIC_DIM, dtype=np.float32))
    path.write_bytes(b"not a real npz file")
    assert load_valid_embedding(sample) is None  # 损坏 -> 删除
    assert not path.exists()


def test_get_or_generate_miss_then_hit(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(tmp_path / "emb"))
    samples = [
        _sample(11, label=1, text="DEFECT change A"),
        _sample(12, label=0, text="normal change B"),
    ]
    encoder = FakeEncoder()

    x1, st1 = get_or_generate_embeddings(samples, encoder=encoder)
    assert x1.shape == (2, SEMANTIC_DIM)
    assert (st1.total, st1.cache_hit, st1.cache_miss, st1.generated) == (2, 0, 2, 2)

    x2, st2 = get_or_generate_embeddings(samples, encoder=encoder)
    assert (st2.total, st2.cache_hit, st2.cache_miss, st2.generated) == (2, 2, 0, 0)
    np.testing.assert_allclose(x1, x2, rtol=1e-6)


# ---------------------------------------------------------------
# 6. LR 训练成功 / 7. Scaler 只 fit train / 9. metrics / 10. 单类别
# ---------------------------------------------------------------

def test_logreg_pipeline_trains_and_metrics():
    rng = np.random.default_rng(2)
    x_train = rng.normal(0, 0.3, (40, 16)).astype(np.float32)
    y_train = (x_train[:, 0] > 0).astype(np.int64)
    x_test = rng.normal(0, 0.3, (10, 16)).astype(np.float32)
    y_test = (x_test[:, 0] > 0).astype(np.int64)

    pipe = sb.make_pipeline(42)
    pipe.fit(x_train, y_train)
    m = sb.evaluate_proba(pipe, x_test, y_test)
    assert set(["accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc",
                "confusion_matrix"]).issubset(m.keys())
    assert m["f1"] > 0.8
    assert m["roc_auc"] is not None and m["roc_auc"] > 0.8


def test_scaler_fit_train_only_test_invisible():
    rng = np.random.default_rng(3)
    x_train = rng.normal(0, 1, (30, 8)).astype(np.float32)
    y_train = (x_train[:, 0] > 0).astype(np.int64)
    x_test_a = rng.normal(0, 1, (10, 8)).astype(np.float32)
    # 即使测试集分布被恶意平移，fit 阶段也不应受影响
    x_test_b = x_test_a + 1000.0

    p1, p2 = sb.make_pipeline(42), sb.make_pipeline(42)
    p1.fit(x_train, y_train)
    p2.fit(x_train, y_train)
    np.testing.assert_allclose(
        p1.named_steps["scaler"].mean_, p2.named_steps["scaler"].mean_
    )
    np.testing.assert_allclose(
        p1.named_steps["logreg"].coef_, p2.named_steps["logreg"].coef_
    )
    # scaler 均值 = train 均值（无 test 污染）
    np.testing.assert_allclose(
        p1.named_steps["scaler"].mean_, x_train.mean(axis=0), atol=1e-6
    )
    _ = p1.predict(x_test_a)
    _ = p2.predict(x_test_b)


def test_evaluate_proba_single_class_raises():
    rng = np.random.default_rng(4)
    x = rng.normal(size=(8, 6)).astype(np.float32)
    y = np.zeros(8, dtype=np.int64)
    pipe = sb.make_pipeline(42)
    # 用两类数据把管道 fit 出来，但评估集只有一类 -> 必须报错
    x_fit = rng.normal(size=(20, 6)).astype(np.float32)
    y_fit = (rng.normal(size=20) > 0).astype(np.int64)
    pipe.fit(x_fit, y_fit)
    with pytest.raises(sb.SemanticBaselineError):
        sb.evaluate_proba(pipe, x, y, "test")


# ---------------------------------------------------------------
# 8/11/12/13. 主实验端到端（真实 64 样本划分 + 伪 embedding）
# ---------------------------------------------------------------

def test_run_experiment_versioning_files_modelinfo(monkeypatch, tmp_path):
    monkeypatch.setattr(sb, "get_or_generate_embeddings", _signal_embeddings)

    # 8) test 不参与训练：记录 Pipeline.fit 实际见到的训练矩阵（模块级间谍可 pickle）
    CAPTURED_FITS.clear()
    monkeypatch.setattr(Pipeline, "fit", _capturing_pipeline_fit)

    models_dir = tmp_path / "models"
    exp_json = tmp_path / "results" / "exp.json"
    exp_csv = tmp_path / "results" / "exp.csv"
    cmp_json = tmp_path / "results" / "cmp.json"
    ft_metrics = tmp_path / "ft_metrics.json"
    ft_metrics.write_text(json.dumps({
        "accuracy": 0.3, "precision": 0.25, "recall": 0.6667,
        "f1": 0.3636, "roc_auc": 0.5714, "pr_auc": 0.5778,
        "confusion_matrix": {"tn": 1, "fp": 6, "fn": 1, "tp": 2},
    }), encoding="utf-8")

    fake_conn = FakeConn()
    common = dict(
        models_dir=models_dir, experiment_json=exp_json, experiment_csv=exp_csv,
        comparison_json=cmp_json, finetune_metrics_json=ft_metrics,
    )

    r1 = sb.run_semantic_experiment(seed=42, conn=fake_conn, **common)
    assert r1.version == 1
    assert (models_dir / "codebert-semantic-lr_v1.joblib").exists()
    assert (models_dir / "codebert-semantic-lr_v1.meta.json").exists()
    assert exp_json.exists() and exp_csv.exists() and cmp_json.exists()
    assert len(fake_conn.inserts) == 1
    params = fake_conn.inserts[0]
    assert params[0] == "CodeBERT Semantic Baseline"
    assert params[1] == "CODEBERT_SEMANTIC_LR"
    assert params[2] == "SEMANTIC"
    assert params[3] == "v1"
    assert params[4] == "Transformers + scikit-learn"

    # 8) test 不参与训练：fit 只见 44 条 train（每次 run 只 fit 一次）
    assert CAPTURED_FITS and all(n == 44 for n, _ in CAPTURED_FITS)
    train_ids = r1.groups["train"]
    assert len(train_ids) == 44 and len(r1.groups["val"]) == 10 and len(r1.groups["test"]) == 10

    # 9) 指标键齐全且 ROC-AUC 未伪造
    for k in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"):
        assert isinstance(r1.metrics[k], float)
    cm = r1.metrics["confusion_matrix"]
    assert cm["tn"] + cm["fp"] + cm["fn"] + cm["tp"] == 10

    # 11) 版本不覆盖：再训一次 -> v2，v1 原样保留
    r2 = sb.run_semantic_experiment(seed=42, conn=fake_conn, **common)
    assert r2.version == 2
    assert (models_dir / "codebert-semantic-lr_v1.joblib").exists()
    assert (models_dir / "codebert-semantic-lr_v2.joblib").exists()
    assert len(fake_conn.inserts) == 2

    # 13) 实验 json/csv 内容
    data = json.loads(exp_json.read_text(encoding="utf-8"))
    assert data["dataset_stats"]["positive"] == 20
    assert data["dataset_stats"]["negative"] == 44
    assert data["cache"]["cache_miss"] == 64
    with open(exp_csv, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "version" and len(rows) == 2

    cmp_data = json.loads(cmp_json.read_text(encoding="utf-8"))
    assert set(cmp_data["models"].keys()) == {
        "CodeBERT Fine-tuning", "CodeBERT Semantic LogisticRegression"
    }
    diff = cmp_data["absolute_difference_semantic_minus_finetuning"]
    assert set(diff.keys()) == {
        "accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"
    }


def test_next_version_respects_db(tmp_path):
    assert sb.next_version(tmp_path, conn=None) == 1
    conn = FakeConn(db_versions=[{"model_version": "v3"}])
    assert sb.next_version(tmp_path, conn=conn) == 4


# ---------------------------------------------------------------
# 14. multi-seed 统计
# ---------------------------------------------------------------

def test_multiseed_stats_and_files(monkeypatch, tmp_path):
    monkeypatch.setattr(ms, "get_or_generate_embeddings", _signal_embeddings)
    json_path = tmp_path / "multiseed.json"
    csv_path = tmp_path / "multiseed.csv"

    result = ms.run_multiseed(
        [42, 52, 62, 72, 82], persist=True,
        json_path=json_path, csv_path=csv_path,
    )
    assert len(result["per_seed"]) == 5
    assert [r["seed"] for r in result["per_seed"]] == [42, 52, 62, 72, 82]

    for key in ("f1", "roc_auc", "pr_auc"):
        values = np.array([r[key] for r in result["per_seed"]], dtype=np.float64)
        assert result["summary"][key]["mean"] == pytest.approx(round(float(values.mean()), 6))
        assert result["summary"][key]["std"] == pytest.approx(
            round(float(values.std(ddof=0)), 6)
        )
        assert len(result["summary"][key]["values"]) == 5

    assert json.loads(json_path.read_text(encoding="utf-8"))["seeds"] == [42, 52, 62, 72, 82]
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 6  # 表头 + 5 seed


# ---------------------------------------------------------------
# 15/16/17/18. 标签审计 / 候选导出 / MANUAL+DATASET 保护
# ---------------------------------------------------------------

def test_label_audit(monkeypatch, tmp_path):
    conn = FakeConn(
        overall={"total": 500, "deleted": 0, "label_0": 44, "label_1": 20, "label_null": 436},
        cross_rows=[
            {"label_source": "MANUAL", "defect_label": "0", "cnt": 44},
            {"label_source": "MANUAL", "defect_label": "1", "cnt": 20},
            {"label_source": "NULL", "defect_label": "NULL", "cnt": 436},
        ],
    )
    j, c = tmp_path / "audit.json", tmp_path / "audit.csv"
    report = audit_labels(conn, persist=True, json_path=j, csv_path=c)
    assert report["overall"]["total_rows"] == 500
    assert report["overall"]["defect_label_0"] == 44
    assert report["overall"]["defect_label_1"] == 20
    assert report["overall"]["defect_label_null"] == 436
    assert report["by_label_source"]["MANUAL"]["label_1"] == 20
    assert report["by_label_source"]["NULL"]["label_null"] == 436
    saved = json.loads(j.read_text(encoding="utf-8"))
    assert saved["overall"]["defect_label_null"] == 436
    assert c.exists()


def test_export_labeling_candidates(tmp_path):
    conn = FakeConn(
        candidate_rows=[
            {"id": 1001, "commit_hash": "h1001", "commit_time": "2024-01-01 10:00:00",
             "author_name": "alice", "commit_message": "fix bug\nline2",
             "added_lines": 12, "deleted_lines": 3, "changed_files": 2,
             "defect_label": None, "label_source": None},
            {"id": 1002, "commit_hash": "h1002", "commit_time": "2024-01-02 11:00:00",
             "author_name": "bob", "commit_message": "refactor",
             "added_lines": 1, "deleted_lines": 1, "changed_files": 1,
             "defect_label": None, "label_source": None},
        ],
        file_rows=[
            {"commit_id": 1001, "new_file_path": "src/a.py", "old_file_path": None,
             "file_extension": ".py", "change_type": "MODIFY",
             "added_lines": 12, "deleted_lines": 3},
        ],
    )
    out = tmp_path / "labeling_candidates.csv"
    result = export_labeling_candidates(conn, output_path=out, persist=True)
    assert result["rows"] == 2
    with open(out, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == [
            "commit_id", "commit_hash", "commit_time", "author_name", "commit_message",
            "added_lines", "deleted_lines", "changed_files",
            "current_defect_label", "label_source", "file_paths", "diff_summary",
        ]
        rows = list(reader)
    assert rows[0]["commit_id"] == "1001"
    assert rows[0]["current_defect_label"] == ""
    assert rows[0]["label_source"] == ""
    assert "src/a.py" in rows[0]["file_paths"]
    assert "\n" not in rows[0]["commit_message"]
    assert rows[1]["diff_summary"].startswith("no commit_file rows")


def test_manual_and_dataset_labels_protected():
    with pytest.raises(LabelProtectionError):
        assert_no_protected_labels(
            [{"commit_id": 1, "label_source": "MANUAL", "defect_label": 1}], "SZZ overwrite"
        )
    with pytest.raises(LabelProtectionError):
        assert_no_protected_labels(
            [{"commit_id": 2, "label_source": "DATASET", "defect_label": 0}]
        )
    # NULL / SZZ 候选行不触发保护（本阶段只读，未来 SZZ 仅可处理这些行）
    assert_no_protected_labels([
        {"commit_id": 3, "label_source": None},
        {"commit_id": 4, "label_source": "SZZ"},
    ])


# ---------------------------------------------------------------
# 19. early stopping
# ---------------------------------------------------------------

def test_early_stopping_patience_and_reset():
    es = EarlyStopping(patience=2)
    assert es.step(0.40) is False  # best=0.40
    assert es.step(0.40) is False  # wait=1
    assert es.step(0.40) is True   # wait=2 -> stop
    assert es.stopped and es.best_f1 == 0.40

    es2 = EarlyStopping(patience=2)
    seq = [0.2, 0.1, 0.3, 0.3, 0.3]
    stopped = [es2.step(v) for v in seq]
    # 第 3 个值创新高重置计数，最后两个无提升才触发
    assert stopped == [False, False, False, False, True]


# ---------------------------------------------------------------
# 20. 每轮 train P/R/F1（tiny 模型 CPU 端到端 + early stopping 开启）
# ---------------------------------------------------------------

def test_train_loop_records_train_metrics(tiny_model_dir, tmp_path):
    samples = [
        _sample(100 + i, label=i % 2, text=("DEFECT text " if i % 2 else "normal text ") * 2)
        for i in range(8)
    ]
    tokenizer = FakeListTokenizer(16)
    train_ds = CommitTorchDataset(samples, tokenizer, max_length=16)
    val_ds = CommitTorchDataset(samples[:4], tokenizer, max_length=16)
    train_loader = DataLoader(train_ds, batch_size=2, shuffle=False)
    val_loader = DataLoader(val_ds, batch_size=2, shuffle=False)

    model = CodeBertForDefectPrediction(model_dir=str(tiny_model_dir), dropout=0.0)
    args = TrainArgs(
        epochs=3, learning_rate=1e-3, batch_size=2, grad_accum_steps=1,
        warmup_ratio=0.0, weight_decay=0.0, max_length=16, seed=42,
        early_stopping=True, patience=1, use_amp=False,
    )
    best_dir, last_dir = tmp_path / "best", tmp_path / "last"
    history = train_model(
        model, tokenizer, train_loader, val_loader, samples, args,
        best_dir=best_dir, last_dir=last_dir, force_gpu=False,
    )
    assert 1 <= len(history) <= 3
    for rec in history:
        assert 0.0 <= rec.train_metrics["f1"] <= 1.0
        assert {"precision", "recall", "f1"}.issubset(rec.train_metrics.keys())
        assert {"precision", "recall", "f1"}.issubset(rec.val_metrics.keys())
    assert (best_dir / "model.pt").exists()
    assert (last_dir / "model.pt").exists()
