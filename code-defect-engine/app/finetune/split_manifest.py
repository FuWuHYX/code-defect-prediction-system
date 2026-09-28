"""统一实验划分清单（split manifest）。

CodeBERT Fine-tuning 与 CodeBERT Semantic LR 必须使用完全相同的
train / val / test Commit ID —— 两者都以 data/finetune/splits.json 为准，
本模块把它固化为 results/experiment_split.json，后续所有模型统一读取。

同时如实输出与 XGBoost 正式实验（TIME_BASED 80/20，见
results/baseline_experiment.json）的划分差异，不修改任何一方。
"""

import json
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.finetune.finetune_config import (
    EXPERIMENT_SPLIT_JSON,
    RANDOM_STATE,
    SPLIT_JSON,
    TEST_RATIO,
    VAL_RATIO,
)

logger = get_logger(__name__)

MANIFEST_STRATEGY = "STRATIFIED_70_15_15"
XGBOOST_STRATEGY = "TIME_BASED_80_20"


def load_split_ids(path=None) -> Dict[str, List[int]]:
    path = path or SPLIT_JSON
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    for key in ("train", "val", "test"):
        if key not in data:
            raise ValueError(f"划分文件缺少 {key} 段：{path}")
    return {"train": list(data["train"]), "val": list(data["val"]), "test": list(data["test"])}


def fetch_xgboost_time_based_split(conn, test_size: float = 0.2) -> Dict[str, List[int]]:
    """复算 XGBoost 正式实验口径：有标签样本按 commit_time 升序（同刻按 id），
    较晚 test_size 比例为测试集（与 xgboost_trainer TIME_BASED 一致）。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM commit_info "
            "WHERE is_deleted = 0 AND defect_label IN (0, 1) "
            "ORDER BY commit_time ASC, id ASC"
        )
        ordered = [row["id"] for row in cur.fetchall()]
    n_test = max(1, int(round(len(ordered) * test_size)))
    n_test = min(n_test, len(ordered) - 1)
    return {"train": ordered[:-n_test], "test": ordered[-n_test:]}


def _id_stats(ids: List[int], label_by_id: Dict[int, int]) -> Dict[str, int]:
    pos = sum(1 for i in ids if label_by_id.get(i) == 1)
    return {"total": len(ids), "positive": pos, "negative": len(ids) - pos}


def build_manifest(write: bool = True, path=None) -> dict:
    path = path or EXPERIMENT_SPLIT_JSON
    splits = load_split_ids()

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, defect_label, commit_time FROM commit_info "
                "WHERE is_deleted = 0 AND defect_label IN (0, 1)"
            )
            rows = cur.fetchall()
        label_by_id = {int(r["id"]): int(r["defect_label"]) for r in rows}

        xgb = fetch_xgboost_time_based_split(conn)
    finally:
        conn.close()

    codebert_train_val = set(splits["train"]) | set(splits["val"])
    codebert_test = set(splits["test"])
    xgb_train = set(xgb["train"])
    xgb_test = set(xgb["test"])

    all_labeled = set(label_by_id)
    diff = {
        "codebert_strategy": MANIFEST_STRATEGY,
        "codebert_params": {
            "random_seed": RANDOM_STATE,
            "val_ratio": VAL_RATIO,
            "test_ratio": TEST_RATIO,
            "stratified_by": "defect_label",
        },
        "codebert_counts": {
            "train": _id_stats(splits["train"], label_by_id),
            "val": _id_stats(splits["val"], label_by_id),
            "test": _id_stats(splits["test"], label_by_id),
        },
        "xgboost_strategy": XGBOOST_STRATEGY,
        "xgboost_params": {"test_size": 0.2, "ordered_by": "commit_time ASC, id ASC"},
        "xgboost_counts": {
            "train": _id_stats(xgb["train"], label_by_id),
            "test": _id_stats(xgb["test"], label_by_id),
        },
        "test_set_overlap": {
            "codebert_test_size": len(codebert_test),
            "xgboost_test_size": len(xgb_test),
            "intersection": len(codebert_test & xgb_test),
            "only_in_codebert_test": sorted(codebert_test - xgb_test),
            "only_in_xgboost_test": sorted(xgb_test - codebert_test),
            "jaccard": round(
                len(codebert_test & xgb_test) / len(codebert_test | xgb_test), 4
            ) if (codebert_test | xgb_test) else None,
        },
        "train_set_overlap": {
            "codebert_trainval_size": len(codebert_train_val),
            "xgboost_train_size": len(xgb_train),
            "intersection": len(codebert_train_val & xgb_train),
            "jaccard": round(
                len(codebert_train_val & xgb_train) / len(codebert_train_val | xgb_train), 4
            ) if (codebert_train_val | xgb_train) else None,
        },
        "sample_universe": {
            "labeled_commit_count": len(all_labeled),
            "same_universe": (codebert_train_val | codebert_test) == all_labeled
            and (xgb_train | xgb_test) == all_labeled,
        },
        "note": (
            "两组实验使用相同的 64 个已标注样本，但划分策略不同："
            "CodeBERT 为分层随机 70/15/15（val 用于选 best checkpoint），"
            "XGBoost 正式实验为时间序 80/20（无 val）。测试集仅部分重叠，"
            "跨模型指标比较仅供参考；本 manifest 之后的 CodeBERT 系模型统一按此划分。"
        ),
    }

    manifest = {
        "strategy": MANIFEST_STRATEGY,
        "random_seed": RANDOM_STATE,
        "val_ratio": VAL_RATIO,
        "test_ratio": TEST_RATIO,
        "stratified_by": "defect_label",
        "created_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source_split_file": str(SPLIT_JSON),
        "train_commit_ids": splits["train"],
        "val_commit_ids": splits["val"],
        "test_commit_ids": splits["test"],
        "comparison_with_xgboost_time_based": diff,
    }

    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        logger.info("experiment split manifest written: %s", path)
    return manifest
