"""数据集版本管理测试：禁覆盖 / fingerprint 去重 / 构建产物 / 多项目 / 非法配置。

不访问 DB、不触碰真实 data/datasets，全部在 tmp_path 隔离。
"""

import json

import pytest

from app.dataset_versioning.builder import (
    DatasetSample,
    DatasetVersionError,
    build_dataset,
    load_dataset_version,
    load_split_ids,
    next_dataset_version,
)
from app.dataset_versioning.dedup import (
    assign_duplicate_groups,
    compute_fingerprint,
)


def _ds(cid, label, *, text="text", project="pa", t="2025-01-01 00:00:00",
        commit_hash=None, **kw):
    return DatasetSample(
        commit_id=cid,
        commit_hash=commit_hash or f"h{cid}",
        project_id=1 if project == "pa" else 2,
        project_key=project,
        text=text,
        label=label,
        label_source="MANUAL",
        commit_time=t,
        **kw,
    )


# ---------------------------------------------------------------
# dataset 版本号（禁覆盖 / 自动递增）
# ---------------------------------------------------------------

def test_next_dataset_version_auto_increment(tmp_path):
    assert next_dataset_version(tmp_path) == "dataset_v001"
    (tmp_path / "dataset_v001").mkdir()
    (tmp_path / "dataset_v004").mkdir()
    assert next_dataset_version(tmp_path) == "dataset_v005"


def test_next_dataset_version_explicit_rules(tmp_path):
    (tmp_path / "dataset_v001").mkdir()
    # 已存在 → 禁止覆盖
    with pytest.raises(DatasetVersionError):
        next_dataset_version(tmp_path, "dataset_v001")
    # 合法新版本
    assert next_dataset_version(tmp_path, "dataset_v002") == "dataset_v002"
    # 名字非法
    with pytest.raises(DatasetVersionError):
        next_dataset_version(tmp_path, "v2")
    with pytest.raises(DatasetVersionError):
        next_dataset_version(tmp_path, "../escape")


# ---------------------------------------------------------------
# fingerprint 去重（duplicate sample）
# ---------------------------------------------------------------

def test_fingerprint_normalizes_whitespace():
    a = compute_fingerprint("Fix  bug\n\nin parser", "diff A\nline1")
    b = compute_fingerprint("Fix bug\n in parser", "diff A\nline1")
    c = compute_fingerprint("Fix bug in parser", "diff B\nline1")
    assert a == b, "空白差异不应影响指纹"
    assert a != c, "内容不同必须不同指纹"


def test_assign_duplicate_groups_hash_and_fingerprint():
    # 1) 相同 commit hash（fork / cherry-pick）→ H 组
    # 2) 不同 id 但 message+diff 指纹相同 → F 组；主样本 = 最早 commit_time
    samples = [
        _ds(1, 0, t="2025-01-02", text="same msg", commit_hash="hA"),
        _ds(2, 1, t="2025-01-01", text="same msg", commit_hash="hA"),
        _ds(3, 0, t="2025-03-01", text="other msg", commit_hash="hB"),
        _ds(4, 1, t="2025-02-01", text="other msg", commit_hash="hC"),
        _ds(5, 0, text="unique"),
    ]
    result = assign_duplicate_groups(samples)
    dup_ids = set(result.duplicate_ids)
    # hash 组：2（比 1 早）为主，1 是重复
    assert 1 in dup_ids and 2 not in dup_ids
    # 指纹组：3/4 同文本不同 hash → 4（更早）为主，3 重复
    assert 3 in dup_ids and 4 not in dup_ids
    assert 5 not in dup_ids
    assert result.fingerprint_by_id[1] == result.fingerprint_by_id[2]
    # 组 id 均已标记
    g1 = result.group_by_id[1]
    assert g1 and g1 == result.group_by_id[2]


def test_dedup_samples_keep_one_per_group():
    samples = [
        _ds(i, i % 2, text="dup text", t=f"2025-01-{i:02d}")
        for i in range(1, 6)
    ] + [_ds(9, 1, text="unique text")]
    result = assign_duplicate_groups(samples)
    assert len(set(result.duplicate_ids)) == 4  # 5 条同文本 → 4 条重复
    assert 9 not in result.duplicate_ids


# ---------------------------------------------------------------
# 构建产物 + 禁覆盖
# ---------------------------------------------------------------

def _make_samples(n=20):
    # text 必须各不相同：相同 message+diff 会被 fingerprint 去重折叠
    return [_ds(i, 1 if i % 2 == 0 else 0, text=f"commit msg {i}",
                t=f"2025-01-{i % 28 + 1:02d} 10:00:00")
            for i in range(n)]


def test_build_dataset_artifacts_complete(tmp_path):
    out = build_dataset(
        _make_samples(), strategy="STRATIFIED_RANDOM", seed=42,
        dataset_version="dataset_v001", datasets_root=tmp_path,
    )
    vdir = tmp_path / "dataset_v001"
    for name in ("manifest.json", "samples.json", "labels.csv",
                 "split.json", "statistics.json"):
        assert (vdir / name).exists(), f"缺少产物 {name}"

    manifest = out["manifest"]
    assert manifest["dataset_version"] == "dataset_v001"
    assert manifest["sample_count"] == 20
    assert manifest["positive_count"] == 10
    assert manifest["negative_count"] == 10
    assert manifest["label_sources"] == {"MANUAL": 20}
    assert manifest["builder_version"]
    assert "created_at" in manifest

    split_ids = load_split_ids("dataset_v001", tmp_path)
    all_ids = {s.commit_id for s in load_dataset_version("dataset_v001", tmp_path)}
    covered = set(split_ids["train"]) | set(split_ids["val"]) | set(split_ids["test"])
    assert covered == all_ids

    # manifest 落盘内容与返回一致
    with open(vdir / "manifest.json", "r", encoding="utf-8") as fh:
        assert json.load(fh)["dataset_version"] == "dataset_v001"


def test_build_dataset_no_overwrite(tmp_path):
    samples = _make_samples()
    build_dataset(samples, dataset_version="dataset_v001", datasets_root=tmp_path)
    with pytest.raises(DatasetVersionError):
        build_dataset(samples, dataset_version="dataset_v001",
                      datasets_root=tmp_path)
    # 自动递增也不会撞已有目录
    out = build_dataset(samples, datasets_root=tmp_path)
    assert out["manifest"]["dataset_version"] == "dataset_v002"


def test_build_dataset_rejects_empty(tmp_path):
    with pytest.raises(DatasetVersionError):
        build_dataset([], datasets_root=tmp_path)


def test_build_dataset_partial_write_cleaned(tmp_path, monkeypatch):
    """落盘中途失败不得留下半成品版本目录。"""
    import app.dataset_versioning.builder as builder_mod

    samples = _make_samples(8)
    # 修 _dump_json：写 labels.csv 前的最后一步 statistics 时抛错
    orig = builder_mod._dump_json
    calls = {"n": 0}

    def flaky(path, payload):
        calls["n"] += 1
        if calls["n"] == 4:  # manifest/samples/split 成功，statistics 失败
            raise OSError("disk full")
        orig(path, payload)

    monkeypatch.setattr(builder_mod, "_dump_json", flaky)
    with pytest.raises(OSError):
        build_dataset(samples, datasets_root=tmp_path)
    assert not (tmp_path / "dataset_v001").exists(), "半成品目录必须被清理"


# ---------------------------------------------------------------
# 多项目统计
# ---------------------------------------------------------------

def test_build_dataset_multi_project_stats(tmp_path):
    samples = [
        _ds(i, i % 2, text=f"commit msg {i}",
            project=("pa" if i % 3 == 0 else "pb"))
        for i in range(24)
    ]
    out = build_dataset(samples, strategy="STRATIFIED_RANDOM", seed=42,
                        datasets_root=tmp_path)
    assert set(out["manifest"]["projects"]) == {"pa", "pb"}
    assert out["statistics"]["projects"] == {"pa": 8, "pb": 16}
    # project_id 与 project_key 一致进入样本文件
    loaded = load_dataset_version("dataset_v001", tmp_path)
    for s in loaded:
        assert (s.project_key == "pa") == (s.project_id == 1)


# ---------------------------------------------------------------
# projects.yaml 校验（invalid repo 配置）
# ---------------------------------------------------------------

def test_validate_project_spec_rejects_bad_values():
    from app.data_collection.config_loader import ProjectsConfigError, validate_project_spec

    with pytest.raises(ProjectsConfigError):
        validate_project_spec({"name": "bad name!", "url": "https://x/y.git",
                               "branch": "main"}, 1)
    with pytest.raises(ProjectsConfigError):
        validate_project_spec({"name": "ok", "url": "ftp://x/y.git",
                               "branch": "main"}, 1)
    with pytest.raises(ProjectsConfigError):
        validate_project_spec({"name": "ok", "url": "https://",
                               "branch": "main"}, 1)
    with pytest.raises(ProjectsConfigError):
        validate_project_spec({"name": "ok", "url": "https://x/y.git",
                               "branch": "main\x00"}, 1)
    with pytest.raises(ProjectsConfigError):
        validate_project_spec({"name": "ok", "url": "https://x/y.git",
                               "branch": "main", "max_commits": 999999}, 1)


def test_load_projects_yaml_duplicate_names(tmp_path):
    from app.data_collection.config_loader import ProjectsConfigError, load_projects_yaml

    cfg = tmp_path / "projects.yaml"
    cfg.write_text(
        "projects:\n"
        "  - name: same\n    url: https://github.com/a/same.git\n    branch: main\n"
        "  - name: same\n    url: https://github.com/b/same.git\n    branch: main\n",
        encoding="utf-8",
    )
    with pytest.raises(ProjectsConfigError):
        load_projects_yaml(cfg)
