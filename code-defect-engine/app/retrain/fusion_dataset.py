"""Final Fusion 前置数据：15 维 JIT + 768 维 CodeBERT Embedding = 783 维。

产物：
    data/fusion/fusion_dataset.npz      全部有效样本的融合特征
    results/fusion_dataset_report.json  维度 / 分布 / 质检报告

硬性校验（任一不通过直接报错，绝不带病产出）：
    - feature shape == (n, 783)，JIT=15，embedding=768；
    - 无 NaN / Infinity；
    - 无缺失 embedding / 缺失 JIT / 缺失 label；
    - 无重复 commit_id；
    - train/val/test 两两不交且并集等于样本宇宙。

embedding 为冻结 CodeBERT 的 CLS 表征（无监督、不含标签信息），
对全样本先于划分计算不构成泄漏；StandardScaler / 任何有监督拟合
留给后续 Final Fusion 阶段且只能 fit train。本阶段不训练任何分类器。
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.core.logger import get_logger
from app.finetune.semantic_cache import get_or_generate_embeddings
from app.finetune.split_manifest import load_split_ids
from app.retrain.final_split import assert_no_leakage
from app.retrain.retrain_config import (
    EMBEDDING_DIM,
    FINAL_SPLIT_JSON,
    FUSION_DIM,
    FUSION_NPZ,
    FUSION_REPORT_JSON,
    JIT_DIM,
)
from app.retrain.unified_data import UnifiedBuildReport, UnifiedSample
from app.schemas.model_schema import FEATURE_NAMES

logger = get_logger(__name__)

EMBEDDING_FEATURE_NAMES = [f"codebert_cls_{i}" for i in range(EMBEDDING_DIM)]


class FusionQualityError(RuntimeError):
    """fusion 数据质检失败（维度 / NaN / 缺失 / 重复 / 泄漏）。"""


def _ordered_samples(
    samples: Sequence[UnifiedSample],
    ids: Dict[str, List[int]],
) -> Tuple[List[UnifiedSample], np.ndarray]:
    """按 train/val/test 顺序（段内按 commit_id 升序）排列，返回 (samples, split_tags)。"""
    by_id = {s.commit_id: s for s in samples}
    ordered: List[UnifiedSample] = []
    tags: List[str] = []
    for name in ("train", "val", "test"):
        for cid in sorted(ids[name]):
            if cid not in by_id:
                raise FusionQualityError(f"{name} 段 id={cid} 在统一宇宙缺失")
            ordered.append(by_id[cid])
            tags.append(name)
    return ordered, np.array(tags, dtype="<U8")


def _label_dist(labels: np.ndarray, tags: np.ndarray, part: str) -> Dict[str, int]:
    sel = labels[tags == part]
    defect = int((sel == 1).sum())
    return {"total": int(len(sel)), "normal": int(len(sel) - defect), "defect": defect}


def build_fusion_dataset(
    samples: Sequence[UnifiedSample],
    *,
    build_report: Optional[UnifiedBuildReport] = None,
    split_json: Path = FINAL_SPLIT_JSON,
    npz_path: Path = FUSION_NPZ,
    report_path: Path = FUSION_REPORT_JSON,
    encoder=None,
    persist: bool = True,
) -> dict:
    """构建并（可选）落盘 783 维 fusion dataset，返回质检报告 dict。"""
    split_json = Path(split_json)
    ids = load_split_ids(split_json)
    universe_ids = [s.commit_id for s in samples]
    assert_no_leakage(ids, universe_ids)

    ordered, tags = _ordered_samples(samples, ids)
    n = len(ordered)

    # ---- 1) JIT 15 维 ----
    jit = np.vstack([np.asarray(s.jit, dtype=np.float32) for s in ordered])
    if jit.shape != (n, JIT_DIM):
        raise FusionQualityError(
            f"JIT 维度异常：expect (n, {JIT_DIM}) actual {jit.shape}"
        )

    # ---- 2) CodeBERT 768 维（冻结缓存，顺序与 ordered 严格一致）----
    commit_samples = [s.commit_sample for s in ordered]
    emb, cache_stats = get_or_generate_embeddings(
        commit_samples, encoder=encoder, expected_dim=EMBEDDING_DIM
    )
    if emb.shape != (n, EMBEDDING_DIM):
        raise FusionQualityError(
            f"embedding 维度异常：expect (n, {EMBEDDING_DIM}) actual {emb.shape}"
        )

    # ---- 3) 拼接 783 维 ----
    features = np.hstack([jit, emb]).astype(np.float32)
    if features.shape != (n, FUSION_DIM):
        raise FusionQualityError(
            f"fusion 总维度异常：expect (n, {FUSION_DIM}) actual {features.shape}"
        )

    # ---- 4) 质检 ----
    commit_ids = np.array([s.commit_id for s in ordered], dtype=np.int64)
    labels = np.array([s.label for s in ordered], dtype=np.int64)

    duplicates = int(len(commit_ids) - len(set(commit_ids.tolist())))
    if duplicates:
        raise FusionQualityError(f"存在重复 commit_id：{duplicates} 个")
    missing_label = int(((labels != 0) & (labels != 1)).sum())
    if missing_label:
        raise FusionQualityError(f"存在缺失/非法 label：{missing_label} 个")
    jit_bad = int((~np.isfinite(jit)).sum())
    emb_bad = int((~np.isfinite(emb)).sum())
    feat_bad = int((~np.isfinite(features)).sum())
    if jit_bad or emb_bad or feat_bad:
        raise FusionQualityError(
            f"存在 NaN/Inf：jit_cells={jit_bad} embedding_cells={emb_bad} "
            f"feature_cells={feat_bad}"
        )
    # embedding 不允许全零行（缺失向量的典型形态）
    zero_rows = int((np.abs(emb).sum(axis=1) == 0).sum())
    if zero_rows:
        raise FusionQualityError(f"存在疑似缺失的全零 embedding 行：{zero_rows} 个")

    train_ids = np.asarray(sorted(ids["train"]), dtype=np.int64)
    val_ids = np.asarray(sorted(ids["val"]), dtype=np.int64)
    test_ids = np.asarray(sorted(ids["test"]), dtype=np.int64)
    leakage = {
        "train_val_intersection": int(len(set(train_ids.tolist()) & set(val_ids.tolist()))),
        "train_test_intersection": int(len(set(train_ids.tolist()) & set(test_ids.tolist()))),
        "val_test_intersection": int(len(set(val_ids.tolist()) & set(test_ids.tolist()))),
        "union_covers_universe": bool(
            set(train_ids.tolist()) | set(val_ids.tolist()) | set(test_ids.tolist())
            == set(universe_ids)
        ),
    }
    if any(v > 0 for k, v in leakage.items() if k.endswith("intersection")) or \
            not leakage["union_covers_universe"]:
        raise FusionQualityError(f"train/test 泄漏校验失败：{leakage}")

    filtered = build_report.as_dict() if build_report is not None else {}
    report = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "split_source": str(split_json).replace("\\", "/"),
        "total_samples": n,
        "normal": int((labels == 0).sum()),
        "defect": int((labels == 1).sum()),
        "split_counts": {
            "train": _label_dist(labels, tags, "train"),
            "val": _label_dist(labels, tags, "val"),
            "test": _label_dist(labels, tags, "test"),
        },
        "dimensions": {
            "jit_dim": int(jit.shape[1]),
            "embedding_dim": int(emb.shape[1]),
            "total_dim": int(features.shape[1]),
            "total_dim_expected": FUSION_DIM,
            "total_dim_is_783": bool(features.shape[1] == FUSION_DIM == 783),
            "feature_order": "JIT(15) + CodeBERT_CLS(768)",
            "jit_feature_names": list(FEATURE_NAMES),
        },
        "quality_checks": {
            "nan_inf_jit_cells": jit_bad,
            "nan_inf_embedding_cells": emb_bad,
            "nan_inf_feature_cells": feat_bad,
            "zero_embedding_rows": zero_rows,
            "duplicate_commit_ids": duplicates,
            "missing_label_count": missing_label,
            "missing_jit_filtered": filtered.get("missing_jit_feature_count", 0),
            "empty_text_filtered": filtered.get("empty_text_count", 0),
            "sanitized_jit_cells": filtered.get("sanitized_jit_cells", 0),
            "total_filtered_from_labeled_universe": filtered.get("filtered_count", 0),
            "leakage": leakage,
            "passed": True,
        },
        "embedding_cache": cache_stats.as_dict(),
        "npz_path": str(npz_path).replace("\\", "/"),
        "npz_arrays": [
            "commit_ids", "labels", "split", "jit_features",
            "codebert_embeddings", "fusion_features",
            "train_commit_ids", "val_commit_ids", "test_commit_ids",
        ],
        "note": (
            "embedding 为冻结无监督表征；本阶段只准备数据，"
            "不训练 Final Fusion Classifier。"
        ),
    }

    if persist:
        npz_path = Path(npz_path)
        npz_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            npz_path,
            commit_ids=commit_ids,
            labels=labels,
            split=tags,
            jit_features=jit,
            codebert_embeddings=emb.astype(np.float32),
            fusion_features=features,
            train_commit_ids=train_ids,
            val_commit_ids=val_ids,
            test_commit_ids=test_ids,
            jit_feature_names=np.asarray(FEATURE_NAMES),
            embedding_version=np.asarray("codebert-base-cls-v1"),
            random_seed=np.int64(42),
            generated_at=np.asarray(report["generated_time"]),
        )
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        logger.info(
            "fusion dataset written: %s shape=%s report=%s",
            npz_path, features.shape, report_path,
        )
    return report
