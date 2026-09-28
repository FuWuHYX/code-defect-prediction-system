"""split 升级策略测试：无交集 / 全覆盖 / project holdout 隔离 / time-based 防泄漏。

旧 64 条固定 split（STRATIFIED_70_15_15 seed=42）不在本文件——
其行为由 app/finetune/splitting 原有实现保证，本阶段绝不改动。
"""

import pytest

from app.dataset_versioning.builder import DatasetSample
from app.dataset_versioning.splits import (
    SplitError,
    split_project_holdout,
    split_samples,
    split_stratified,
    split_time_based,
)


def _ds(cid, label, *, project="pa", t="2025-01-01 00:00:00"):
    return DatasetSample(
        commit_id=cid,
        commit_hash=f"h{cid}",
        project_id=1 if project == "pa" else 2,
        project_key=project,
        text=f"text {cid}",
        label=label,
        label_source="MANUAL",
        commit_time=t,
    )


def _balanced(n, *, projects=("pa",), start="2025-01-01 00:00:00"):
    """n 条正负交替样本；时间逐条 +1 天。

    项目按下标 (i // 2) 轮转，避免与 i % 2 的标签奇偶相关
    （否则某个项目只拿到单一类别，holdout 无法分层）。
    """
    from datetime import datetime, timedelta

    t0 = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
    return [
        _ds(
            i,
            1 if i % 2 == 0 else 0,
            project=projects[(i // 2) % len(projects)],
            t=(t0 + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"),
        )
        for i in range(n)
    ]


def _ids(samples):
    return {s.commit_id for s in samples}


def _assert_partition(train, val, test):
    tr, va, te = _ids(train), _ids(val), _ids(test)
    assert not (tr & va), "train/val 交集"
    assert not (tr & te), "train/test 交集"
    assert not (va & te), "val/test 交集"


def _assert_both_classes(part, name):
    labels = {s.label for s in part}
    assert labels == {0, 1}, f"{name} 段类别不全：{labels}"


# ---------------------------------------------------------------
# STRATIFIED_RANDOM
# ---------------------------------------------------------------

def test_stratified_random_partition_and_ratio():
    samples = _balanced(200)
    out = split_stratified(samples, val_ratio=0.15, test_ratio=0.15, seed=42)
    _assert_partition(out.train, out.val, out.test)
    assert _ids(out.train) | _ids(out.val) | _ids(out.test) == _ids(samples)
    for part in (out.train, out.val, out.test):
        _assert_both_classes(part, "stratified")
    counts = out.counts()
    # sklearn test_size 按上取整：200 条 70/15/15 → test=30，val≈30（±1）
    assert counts["test"]["total"] == 30
    assert counts["train"]["total"] + counts["val"]["total"] == 170
    assert counts["train"]["total"] > counts["val"]["total"]


def test_stratified_random_seed_reproducible():
    samples = _balanced(120)
    a = split_stratified(samples, val_ratio=0.15, test_ratio=0.15, seed=42)
    b = split_stratified(samples, val_ratio=0.15, test_ratio=0.15, seed=42)
    assert _ids(a.train) == _ids(b.train)
    c = split_stratified(samples, val_ratio=0.15, test_ratio=0.15, seed=7)
    assert _ids(a.train) != _ids(c.train)


# ---------------------------------------------------------------
# TIME_BASED（防时间泄漏）
# ---------------------------------------------------------------

def test_time_based_no_leakage():
    samples = _balanced(200)
    out = split_time_based(samples, val_ratio=0.15, test_ratio=0.15, seed=42)

    def _t(part):
        return [s.commit_time for s in part if s.commit_time]

    assert max(_t(out.train)) <= min(_t(out.val)), "train 晚于 val → 时间泄漏"
    assert max(_t(out.val)) <= min(_t(out.test)), "val 晚于 test → 时间泄漏"
    _assert_partition(out.train, out.val, out.test)
    assert out.metadata.get("time_order")


def test_time_based_undated_samples_stay_out_of_train():
    """无时间样本允许存在，但只能落在尾部（val/test），绝不进 train。"""
    samples = _balanced(120)
    undated = [0, 50]
    for cid in undated:
        samples[cid].commit_time = None
    out = split_time_based(samples, val_ratio=0.15, test_ratio=0.15, seed=42)
    train_ids = _ids(out.train)
    for cid in undated:
        assert cid not in train_ids, "undated 样本不得进入 train"
    _assert_partition(out.train, out.val, out.test)


# ---------------------------------------------------------------
# PROJECT_HOLDOUT（跨项目泛化）
# ---------------------------------------------------------------

def test_project_holdout_isolation():
    samples = _balanced(240, projects=("pa", "pb", "pc", "pd"))
    out = split_project_holdout(
        samples, holdout_projects=["pd"], val_ratio=0.15, test_ratio=0.15,
        seed=42,
    )
    # holdout 项目全部且只在 test
    assert all(s.project_key == "pd" for s in out.test)
    assert all(s.commit_id not in _ids(out.test) for s in out.train)
    assert all(s.commit_id not in _ids(out.test) for s in out.val)
    # 非 holdout 项目绝不进入 test
    assert all(s.project_key != "pd" for s in out.train + out.val)
    _assert_partition(out.train, out.val, out.test)
    for part in (out.train, out.val):
        _assert_both_classes(part, "holdout-train/val")
    assert out.metadata["holdout_projects"] == ["pd"]


def test_project_holdout_unknown_project_rejected():
    samples = _balanced(60, projects=("pa",))
    with pytest.raises(SplitError):
        split_project_holdout(samples, holdout_projects=["nope"],
                              val_ratio=0.15, test_ratio=0.15, seed=42)


def test_project_holdout_all_projects_rejected():
    samples = _balanced(60, projects=("pa", "pb"))
    with pytest.raises(SplitError):
        split_project_holdout(samples, holdout_projects=["pa", "pb"],
                              val_ratio=0.15, test_ratio=0.15, seed=42)


# ---------------------------------------------------------------
# split_samples 分发 + 通用校验
# ---------------------------------------------------------------

def test_split_samples_dispatch_and_aliases():
    samples = _balanced(100)
    for name in ("STRATIFIED_RANDOM", "stratified-random"):
        out = split_samples(samples, strategy=name, seed=42)
        _assert_partition(out.train, out.val, out.test)
    out = split_samples(samples, strategy="time-based", seed=42)
    _assert_partition(out.train, out.val, out.test)
    two_projects = _balanced(100, projects=("pa", "pb"))
    out = split_samples(two_projects, strategy="PROJECT_HOLDOUT", seed=42,
                        holdout_projects=["pa"])
    _assert_partition(out.train, out.val, out.test)


def test_split_samples_unknown_strategy():
    with pytest.raises(SplitError):
        split_samples(_balanced(30), strategy="MAGIC")


def test_split_samples_single_class_rejected():
    samples = [_ds(i, 1) for i in range(20)]
    with pytest.raises(SplitError):
        split_samples(samples, strategy="STRATIFIED_RANDOM", seed=42)


def test_split_scopes_have_no_overlap_between_two_datasets():
    """两次独立划分（模拟 v001 / v002 全量快照）各自内部无交集。"""
    samples = _balanced(80)
    a = split_samples(samples, strategy="STRATIFIED_RANDOM", seed=42)
    b = split_samples(samples, strategy="STRATIFIED_RANDOM", seed=43)
    for split in (a, b):
        _assert_partition(split.train, split.val, split.test)
