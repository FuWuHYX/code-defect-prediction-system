"""增量训练评估：固定口径对比 v1（base）vs v2（incremental）。

四类口径（规格二十）：
    old_test        base 数据集固化 split 的 test 段（固定旧测试集）
    new_val         新数据集固化 split 的 val 段
    new_test        新数据集固化 split 的 test 段
    combined_test   old_test ∪ new_test（按 commit_id 去重）
    project_holdout 可选：--holdout-projects 指定 project_key 的全部样本
                    （新数据集中）；用于跨项目泛化观察

指标：Accuracy / Precision / Recall / F1 / ROC-AUC / PR-AUC / Confusion Matrix
（复用 model_evaluator.evaluate；单类口径 roc/pr 自动为 None 并附 note）。

泄漏提示：old_test 样本在新数据集重新划分后可能落入 v2 的训练集，
报告会统计 old_test ∩ new_train 的数量并标注，指标仅作参考。
输出：results/incremental/v1_vs_v2.json + v1_vs_v2.csv
"""

import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np

from app.core.logger import get_logger
from app.model import model_evaluator

logger = get_logger(__name__)

INCREMENTAL_RESULTS_DIR = Path(os.getenv(
    "INCREMENTAL_RESULTS_DIR",
    str(Path(__file__).resolve().parents[2] / "results" / "incremental"),
))

V1_VS_V2_JSON = INCREMENTAL_RESULTS_DIR / "v1_vs_v2.json"
V1_VS_V2_CSV = INCREMENTAL_RESULTS_DIR / "v1_vs_v2.csv"


def build_eval_scopes(
    base_test_samples: List,
    new_val_samples: List,
    new_test_samples: List,
    new_train_ids: Optional[List[int]] = None,
    holdout_samples: Optional[List] = None,
) -> Dict[str, dict]:
    """组装评估口径；每个 scope = {"samples": [...], "note": str}。

    样本对象只要求具备 commit_id / label 及供特征构建的字段。
    """
    scopes: Dict[str, dict] = {}

    new_train_set = set(int(i) for i in (new_train_ids or []))
    old_ids = {int(s.commit_id) for s in base_test_samples}
    leaked = len(old_ids & new_train_set)

    scopes["old_test"] = {
        "samples": list(base_test_samples),
        "note": (
            f"base dataset 固化 test 段（{len(old_ids)} 条）；"
            f"其中 {leaked} 条已进入新数据集 train 段，v2 指标含训练泄漏，仅作参考"
            if leaked else "base dataset 固化 test 段（无训练泄漏）"
        ),
    }
    scopes["new_val"] = {
        "samples": list(new_val_samples),
        "note": "新数据集固化 val 段（v2 训练未接触）",
    }
    scopes["new_test"] = {
        "samples": list(new_test_samples),
        "note": "新数据集固化 test 段（v1/v2 均未训练）",
    }

    combined: Dict[int, object] = {}
    for s in list(base_test_samples) + list(new_test_samples):
        combined[int(s.commit_id)] = s
    scopes["combined_test"] = {
        "samples": [combined[k] for k in sorted(combined)],
        "note": "old_test ∪ new_test 去重合并",
    }

    if holdout_samples:
        scopes["project_holdout"] = {
            "samples": list(holdout_samples),
            "note": "指定 project_key 的全部样本（跨项目泛化观察）",
        }
    return scopes


def evaluate_scopes(
    model,
    scopes: Dict[str, dict],
    feature_builder: Callable[[List], tuple],
) -> Dict[str, dict]:
    """逐口径评估，返回 {scope: metrics_dict}（EvaluationMetrics dump）。"""
    out: Dict[str, dict] = {}
    for scope, info in scopes.items():
        samples = info["samples"]
        if not samples:
            out[scope] = {"metric_note": "口径样本为空，跳过", "n_samples": 0}
            continue
        X, y = feature_builder(samples)
        metrics = model_evaluator.evaluate(model, X, y)
        record = metrics.model_dump(mode="json")
        record["n_samples"] = int(len(samples))
        record["note"] = info["note"]
        out[scope] = record
        logger.info(
            "scope=%s n=%d acc=%.4f f1=%.4f",
            scope, len(samples), record.get("accuracy") or 0.0,
            record.get("f1") or 0.0,
        )
    return out


def write_v1_vs_v2(payload: dict, json_path=None, csv_path=None) -> dict:
    """落盘 v1_vs_v2 对比报告（JSON 全量 + CSV 扁平行）。"""
    json_path = Path(json_path or V1_VS_V2_JSON)
    csv_path = Path(csv_path or V1_VS_V2_CSV)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    rows = _flatten_rows(payload)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    logger.info("v1_vs_v2 written: %s / %s", json_path, csv_path)
    return {"json": str(json_path), "csv": str(csv_path)}


def build_report(
    *,
    family: str,
    base_model_path: str,
    base_version_label: str,
    new_model_path: str,
    new_version_label: str,
    base_dataset_version: str,
    new_dataset_version: str,
    delta: dict,
    class_stats: dict,
    replay_ratio: float,
    replay_samples: int,
    incremental_samples: int,
    train_seconds: float,
    scopes_v1: Dict[str, dict],
    scopes_v2: Dict[str, dict],
    extra: Optional[dict] = None,
) -> dict:
    """组装 v1_vs_v2 报告 payload（含逐口径差值）。"""
    diff = {}
    for scope in scopes_v2:
        v1_m, v2_m = scopes_v1.get(scope, {}), scopes_v2.get(scope, {})
        diff[scope] = {
            k: (
                None
                if v1_m.get(k) is None or v2_m.get(k) is None
                else round(float(v2_m[k]) - float(v1_m[k]), 6)
            )
            for k in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc")
        }

    report = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "family": family,
        "models": {
            "v1_base": {
                "model_path": base_model_path,
                "version": base_version_label,
            },
            "v2_incremental": {
                "model_path": new_model_path,
                "version": new_version_label,
            },
        },
        "datasets": {
            "base_dataset_version": base_dataset_version,
            "new_dataset_version": new_dataset_version,
        },
        "delta": delta,
        "class_stats": class_stats,
        "replay": {
            "ratio": replay_ratio,
            "replay_samples": replay_samples,
            "incremental_samples": incremental_samples,
        },
        "train_seconds": round(train_seconds, 3),
        "v1_metrics": scopes_v1,
        "v2_metrics": scopes_v2,
        "v2_minus_v1": diff,
        "confusion_matrices": {
            scope: {
                "v1": scopes_v1.get(scope, {}).get("confusion_matrix"),
                "v2": scopes_v2.get(scope, {}).get("confusion_matrix"),
            }
            for scope in scopes_v2
        },
    }
    if extra:
        report.update(extra)
    return report


def _flatten_rows(payload: dict) -> List[dict]:
    rows: List[dict] = []
    family = payload["family"]
    for tag, scopes in (("v1", payload["v1_metrics"]), ("v2", payload["v2_metrics"])):
        for scope, m in scopes.items():
            if not m:
                continue
            cm = m.get("confusion_matrix") or [[None, None], [None, None]]
            rows.append({
                "family": family,
                "model": tag,
                "model_version": payload["models"]
                    .get(f"{tag}_base" if tag == "v1" else f"{tag}_incremental", {})
                    .get("version", ""),
                "scope": scope,
                "n_samples": m.get("n_samples", 0),
                "accuracy": m.get("accuracy"),
                "precision": m.get("precision"),
                "recall": m.get("recall"),
                "f1": m.get("f1"),
                "roc_auc": m.get("roc_auc"),
                "pr_auc": m.get("pr_auc"),
                "tn": cm[0][0], "fp": cm[0][1], "fn": cm[1][0], "tp": cm[1][1],
            })
    return rows
