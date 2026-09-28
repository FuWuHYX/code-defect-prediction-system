"""固化统一 split：70/15/15 stratified，random_seed=42。

唯一事实源：results/final_experiment_split.json
    - 顶层即含 {"train": [...], "val": [...], "test": [...]}，
      与 app.finetune.split_manifest.load_split_ids 直接兼容；
    - 另含 train_commit_ids/val_commit_ids/test_commit_ids 别名、
      标签分布、种子、比例、数据集文件路径。

五个模型（XGBoost×3 / Semantic LR / Fine-tuning）必须且只能通过
group_by_manifest() 消费本文件，禁止任何下游再自行 split。

划分算法直接复用 app.finetune.splitting.stratified_split（两次
train_test_split，同 seed=42 同口径），因此与旧 data/finetune/splits.json
在同一样本宇宙上结果完全一致，但本文件是本阶段唯一允许的来源。
"""

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from app.core.logger import get_logger
from app.finetune.data_source import CommitSample
from app.finetune.split_manifest import load_split_ids
from app.finetune.splitting import SplitResult, stratified_split
from app.retrain.retrain_config import (
    FINAL_DATASET_JSON,
    FINAL_SPLIT_JSON,
    RANDOM_SEED,
    SPLIT_STRATEGY,
    TEST_RATIO,
    VAL_RATIO,
)
from app.retrain.unified_data import UnifiedBuildReport, UnifiedSample

logger = get_logger(__name__)


class SplitLeakageError(RuntimeError):
    """split 交集非空 / 未覆盖宇宙 / 含宇宙外 id。"""


# ---------------------------------------------------------------
# 划分
# ---------------------------------------------------------------

def make_unified_split(
    samples: Sequence[UnifiedSample],
    *,
    seed: int = RANDOM_SEED,
    val_ratio: float = VAL_RATIO,
    test_ratio: float = TEST_RATIO,
) -> SplitResult:
    """对统一样本做分层划分（复用既有算法，UnifiedSample 具备 .label/.commit_id）。"""
    return stratified_split(
        list(samples), val_ratio=val_ratio, test_ratio=test_ratio, seed=seed
    )


def split_id_lists(split: SplitResult) -> Dict[str, List[int]]:
    return {
        "train": [s.commit_id for s in split.train],
        "val": [s.commit_id for s in split.val],
        "test": [s.commit_id for s in split.test],
    }


def _part_distribution(samples: Sequence[UnifiedSample]) -> Dict[str, int]:
    pos = sum(1 for s in samples if s.label == 1)
    return {"total": len(samples), "normal": len(samples) - pos, "defect": pos}


def assert_no_leakage(
    ids: Dict[str, List[int]], universe_ids: Sequence[int]
) -> None:
    """三段两两不相交，且并集恰好等于宇宙（不多不少）。"""
    train, val, test = set(ids["train"]), set(ids["val"]), set(ids["test"])
    universe = set(universe_ids)

    overlaps = []
    if train & val:
        overlaps.append(f"train∩val={sorted(train & val)[:5]}")
    if train & test:
        overlaps.append(f"train∩test={sorted(train & test)[:5]}")
    if val & test:
        overlaps.append(f"val∩test={sorted(val & test)[:5]}")
    if overlaps:
        raise SplitLeakageError("split 存在集合重叠（数据泄漏）：" + "; ".join(overlaps))

    union = train | val | test
    missing = universe - union
    extra = union - universe
    if missing or extra:
        raise SplitLeakageError(
            f"split 未完整覆盖样本宇宙：missing={sorted(missing)[:5]} "
            f"extra={sorted(extra)[:5]}"
        )
    if not train or not val or not test:
        raise SplitLeakageError("train/val/test 任一段为空均不合法")


# ---------------------------------------------------------------
# CodeBERT 文本数据集（与 commit_dataset.json 同 schema，新文件名）
# ---------------------------------------------------------------

def write_final_dataset_json(
    samples: Sequence[UnifiedSample],
    build_report: UnifiedBuildReport,
    path: Path = FINAL_DATASET_JSON,
) -> Path:
    """输出统一 CodeBERT 数据集（load_dataset_json 可直接读取）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "report": {
            **build_report.as_dict(),
            "note": "统一重训练数据集：与 XGBoost 共用同一批有效样本",
        },
        "samples": [asdict(s.commit_sample) for s in samples],
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    logger.info("final dataset json written: %s (samples=%d)", path, len(samples))
    return path


# ---------------------------------------------------------------
# 固化 split manifest
# ---------------------------------------------------------------

def save_final_split(
    samples: Sequence[UnifiedSample],
    split: SplitResult,
    *,
    path: Path = FINAL_SPLIT_JSON,
    dataset_json: Path = FINAL_DATASET_JSON,
    seed: int = RANDOM_SEED,
    val_ratio: float = VAL_RATIO,
    test_ratio: float = TEST_RATIO,
) -> dict:
    """写 results/final_experiment_split.json，并在写前做泄漏校验。"""
    ids = split_id_lists(split)
    universe_ids = [s.commit_id for s in samples]
    assert_no_leakage(ids, universe_ids)

    manifest = {
        "strategy": SPLIT_STRATEGY,
        "random_seed": seed,
        "val_ratio": val_ratio,
        "test_ratio": test_ratio,
        "stratified_by": "defect_label",
        "created_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sample_universe": (
            "commit_info.is_deleted=0 AND defect_label IN (0,1) "
            "AND feature_data 存在 AND CodeBERT 文本非空"
        ),
        "dataset_json": str(Path(dataset_json).as_posix())
        if Path(dataset_json).is_absolute()
        else str(dataset_json).replace("\\", "/"),
        "total_samples": len(samples),
        "label_distribution": {
            "overall": _part_distribution(samples),
            "train": _part_distribution(split.train),
            "val": _part_distribution(split.val),
            "test": _part_distribution(split.test),
        },
        # load_split_ids 直接读取的三段（保持键名 train/val/test）
        "train": ids["train"],
        "val": ids["val"],
        "test": ids["test"],
        # 语义别名（与旧 experiment_split.json 风格一致）
        "train_commit_ids": ids["train"],
        "val_commit_ids": ids["val"],
        "test_commit_ids": ids["test"],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    logger.info(
        "final split manifest written: %s train=%d val=%d test=%d",
        path, len(ids["train"]), len(ids["val"]), len(ids["test"]),
    )
    return manifest


# ---------------------------------------------------------------
# 统一消费入口：所有模型只能从这里拿分组
# ---------------------------------------------------------------

def group_samples_by_ids(
    samples: Sequence[UnifiedSample],
    ids: Dict[str, List[int]],
) -> Dict[str, List[UnifiedSample]]:
    """按 id 清单分组；split 中任何 id 在宇宙缺失即报错（不静默丢样本）。"""
    by_id = {s.commit_id: s for s in samples}
    groups: Dict[str, List[UnifiedSample]] = {}
    for name in ("train", "val", "test"):
        missing = [cid for cid in ids[name] if cid not in by_id]
        if missing:
            raise SplitLeakageError(
                f"{name} 段存在统一宇宙之外的 commit_id：{missing[:5]}"
            )
        groups[name] = [by_id[cid] for cid in ids[name]]
    return groups


def group_by_manifest(
    samples: Sequence[UnifiedSample],
    manifest_path: Path = FINAL_SPLIT_JSON,
) -> Tuple[Dict[str, List[UnifiedSample]], dict]:
    """读取固化 split 并分组；返回 (groups, manifest)。

    同时再次校验无泄漏（防止 manifest 被人工改坏）。
    """
    manifest_path = Path(manifest_path)
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    ids = load_split_ids(manifest_path)
    universe_ids = [s.commit_id for s in samples]
    assert_no_leakage(ids, universe_ids)
    groups = group_samples_by_ids(samples, ids)
    return groups, manifest


def commit_samples_from_groups(
    groups: Dict[str, List[UnifiedSample]],
) -> Dict[str, List[CommitSample]]:
    """提取 CodeBERT 链路需要的 CommitSample（train/val/test）。"""
    return {
        name: [s.commit_sample for s in groups[name]]
        for name in ("train", "val", "test")
    }
