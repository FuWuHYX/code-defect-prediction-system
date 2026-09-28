"""指标 / 风险等级 / 分层划分的 CPU 单元测试。"""

import pytest

from app.finetune.data_source import CommitSample
from app.finetune.metrics import compute_classification_metrics, risk_level
from app.finetune.splitting import stratified_split


# ---------------------------------------------------------------
# risk_level
# ---------------------------------------------------------------

def test_risk_level_boundaries():
    assert risk_level(0.0) == "LOW"
    assert risk_level(0.2999) == "LOW"
    assert risk_level(0.30) == "MEDIUM"
    assert risk_level(0.6999) == "MEDIUM"
    assert risk_level(0.70) == "HIGH"
    assert risk_level(1.0) == "HIGH"


# ---------------------------------------------------------------
# metrics
# ---------------------------------------------------------------

def test_metrics_perfect_classification():
    y_true = [0, 0, 1, 1]
    probs = [0.1, 0.2, 0.9, 0.8]
    m = compute_classification_metrics(y_true, y_true, probs)
    assert m["accuracy"] == 1.0
    assert m["precision"] == 1.0 and m["recall"] == 1.0 and m["f1"] == 1.0
    assert m["roc_auc"] == 1.0 and m["pr_auc"] == 1.0
    cm = m["confusion_matrix"]
    assert cm == {"tn": 2, "fp": 0, "fn": 0, "tp": 2}


def test_metrics_known_confusion():
    # 2 个误报 + 1 个漏报
    y_true = [0, 0, 0, 1, 1]
    y_pred = [1, 1, 0, 1, 0]
    probs = [0.9, 0.8, 0.2, 0.7, 0.1]
    m = compute_classification_metrics(y_true, y_pred, probs)
    cm = m["confusion_matrix"]
    assert cm == {"tn": 1, "fp": 2, "fn": 1, "tp": 1}
    assert m["accuracy"] == pytest.approx(2 / 5)
    assert m["precision"] == pytest.approx(1 / 3)
    assert m["recall"] == pytest.approx(0.5)
    assert m["support"] == 5
    # AUC 可计算且在合理区间
    assert 0.0 <= m["roc_auc"] <= 1.0


def test_metrics_single_class_auc_is_none():
    m = compute_classification_metrics([0, 0], [0, 0], [0.1, 0.2])
    assert m["roc_auc"] is None and m["pr_auc"] is None
    assert m["accuracy"] == 1.0


# ---------------------------------------------------------------
# stratified split
# ---------------------------------------------------------------

def _sample(i, label):
    return CommitSample(
        commit_id=i, commit_hash=f"h{i}", project_id=1, text=f"text {i}",
        label=label, commit_time=None, label_source=None, diff_source="git",
        used_files=1, skipped_binary=0, skipped_path=0,
        truncated=False, text_chars=10,
    )


def test_split_ratio_and_stratification():
    samples = [_sample(i, 1 if i < 20 else 0) for i in range(40)]
    result = stratified_split(samples, seed=42)
    assert len(result.test) == 6          # 15%
    assert len(result.val) == 6
    assert len(result.train) == 28
    counts = result.counts()
    # 每集正负比例都应保持约 1:1
    for part in ("train", "val", "test"):
        assert counts[part]["positive"] == counts[part]["negative"]


def test_split_reproducible_with_seed():
    samples = [_sample(i, 1 if i % 3 == 0 else 0) for i in range(60)]
    r1 = stratified_split(samples, seed=42)
    r2 = stratified_split(samples, seed=42)
    ids1 = [s.commit_id for s in r1.train]
    ids2 = [s.commit_id for s in r2.train]
    assert ids1 == ids2


def test_split_disjoint_and_full_coverage():
    samples = [_sample(i, 1 if i % 4 == 0 else 0) for i in range(40)]
    r = stratified_split(samples, seed=42)
    ids = {s.commit_id for s in r.train} | {s.commit_id for s in r.val} | {
        s.commit_id for s in r.test
    }
    assert len(ids) == 40


def test_split_rejects_empty_and_single_class():
    with pytest.raises(ValueError):
        stratified_split([])
    with pytest.raises(ValueError):
        stratified_split([_sample(i, 0) for i in range(10)])
