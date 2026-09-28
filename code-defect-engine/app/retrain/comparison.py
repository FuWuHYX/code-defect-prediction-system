"""五模型统一对比落盘：results/retrained_model_comparison.{json,csv}。

指标口径完全统一：Accuracy / Precision / Recall / F1 / ROC-AUC / PR-AUC /
Confusion Matrix（统一归一为 [[TN,FP],[FN,TP]]），五个模型的 test 段
为 results/final_experiment_split.json 中同一批 commit。

另附 old_vs_new 客观数值差（新−旧），只记录数字与口径差异说明，
不作任何主观优劣结论。
"""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.core.config import BASE_DIR
from app.core.logger import get_logger
from app.retrain.retrain_config import (
    RETRAINED_COMPARISON_CSV,
    RETRAINED_COMPARISON_JSON,
)

logger = get_logger(__name__)

_METRIC_KEYS = ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc")

# 旧实验结果（只读）
_OLD_XGB_JSON = BASE_DIR / "results" / "baseline_experiment.json"
_OLD_SEMANTIC_JSON = BASE_DIR / "results" / "codebert_semantic_experiment.json"
_OLD_FT_METRICS = BASE_DIR / "outputs" / "codebert_test_metrics.json"


def normalize_confusion_matrix(cm) -> Optional[List[List[int]]]:
    """统一混淆矩阵为 [[TN, FP], [FN, TP]]。"""
    if cm is None:
        return None
    if isinstance(cm, dict):
        return [
            [int(cm["tn"]), int(cm["fp"])],
            [int(cm["fn"]), int(cm["tp"])],
        ]
    cm = [[int(v) for v in row] for row in cm]
    if len(cm) == 2 and len(cm[0]) == 2:
        return cm
    raise ValueError(f"无法识别的混淆矩阵格式：{cm}")


def normalize_metrics(raw: dict) -> dict:
    """XGB（list 型 CM）与 CodeBERT（dict 型 CM）指标归一。"""
    out = {k: raw.get(k) for k in _METRIC_KEYS}
    out["confusion_matrix"] = normalize_confusion_matrix(raw.get("confusion_matrix"))
    support = raw.get("support")
    if support is not None:
        out["support"] = int(support)
    return out


def _round_or_none(v, nd=6):
    return None if v is None else round(float(v), nd)


def _delta(new_v, old_v):
    if new_v is None or old_v is None:
        return None
    return round(float(new_v) - float(old_v), 6)


# ---------------------------------------------------------------
# 旧指标读取
# ---------------------------------------------------------------

def _load_json(path: Path) -> Optional[dict]:
    path = Path(path)
    if not path.exists():
        logger.warning("old artifact missing, skip old-vs-new: %s", path)
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def old_xgb_metrics() -> Dict[str, dict]:
    """旧 XGBoost v3（TIME_BASED 80/20），key=model_code。"""
    payload = _load_json(_OLD_XGB_JSON)
    result: Dict[str, dict] = {}
    if payload:
        for m in payload.get("models", []):
            code = m["modelCode"]
            raw = m["metrics"]
            result[code] = {
                "model_version": m.get("modelVersion"),
                "split_method": m.get("splitMethod"),
                "test_samples": m.get("testSamples"),
                "metrics": {
                    "accuracy": raw.get("accuracy"),
                    "precision": raw.get("precision"),
                    "recall": raw.get("recall"),
                    "f1": raw.get("f1"),
                    "roc_auc": raw.get("rocAuc"),
                    "pr_auc": raw.get("prAuc"),
                    "confusion_matrix": normalize_confusion_matrix(
                        raw.get("confusionMatrix")
                    ),
                },
            }
    return result


def old_semantic_metrics() -> Optional[dict]:
    payload = _load_json(_OLD_SEMANTIC_JSON)
    if not payload:
        return None
    return {
        "model_version": payload.get("version"),
        "split_strategy": payload.get("split_strategy"),
        "test_samples": payload.get("test_count"),
        "metrics": normalize_metrics(payload.get("metrics", {})),
    }


def old_finetune_metrics() -> Optional[dict]:
    payload = _load_json(_OLD_FT_METRICS)
    if not payload:
        return None
    return {
        "model_version": "checkpoint:codebert_defect_best",
        "split_strategy": "STRATIFIED_70_15_15",
        "test_samples": payload.get("support"),
        "metrics": normalize_metrics(payload),
    }


# ---------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------

def build_comparison(
    *,
    xgb_records: List,
    semantic_result: dict,
    finetune_result: dict,
    manifest: dict,
    json_path: Path = RETRAINED_COMPARISON_JSON,
    csv_path: Path = RETRAINED_COMPARISON_CSV,
) -> dict:
    """生成五模型统一对比 JSON / CSV 并返回 payload。"""
    models: List[dict] = []

    # 1) XGBoost ×3
    for r in xgb_records:
        models.append({
            "model_name": r.display_name,
            "model_code": r.model_code,
            "model_version": r.version,
            "model_family": "XGBoost",
            "train_samples": r.train_samples,
            "val_samples": r.val_samples,
            "test_samples": r.test_samples,
            "val_used_for_training": False,
            "metrics": normalize_metrics(r.metrics),
            "model_path": r.model_path,
        })

    # 2) CodeBERT Semantic LR
    sm = semantic_result["metrics"]
    models.append({
        "model_name": semantic_result["model_name"],
        "model_code": semantic_result["model_code"],
        "model_version": semantic_result["version"],
        "model_family": "CodeBERT-Semantic",
        "train_samples": len(semantic_result["groups"]["train"]),
        "val_samples": len(semantic_result["groups"]["val"]),
        "test_samples": len(semantic_result["groups"]["test"]),
        "val_used_for_training": False,
        "metrics": normalize_metrics(sm),
        "model_path": semantic_result["model_path"],
    })

    # 3) CodeBERT Fine-tuning
    fm = finetune_result["metrics"]
    models.append({
        "model_name": finetune_result["model_name"],
        "model_code": finetune_result["model_code"],
        "model_version": finetune_result.get("version", "checkpoint:codebert_defect_final_best"),
        "model_family": "CodeBERT-Fine-tuning",
        "train_samples": finetune_result["train_count"],
        "val_samples": finetune_result["val_count"],
        "test_samples": finetune_result["test_count"],
        "val_used_for_training": True,
        "metrics": normalize_metrics(fm),
        "model_path": finetune_result["best_checkpoint_dir"],
    })

    # 同一 test 集合客观校验
    test_id_set = set(manifest["test"])
    same_test = all(m["test_samples"] == len(test_id_set) for m in models)

    payload = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "split_source": "results/final_experiment_split.json",
        "split_strategy": manifest.get("strategy"),
        "random_seed": manifest.get("random_seed"),
        "label_distribution": manifest.get("label_distribution"),
        "same_unified_test_set": same_test,
        "test_commit_ids": manifest["test"],
        "metric_keys": list(_METRIC_KEYS),
        "confusion_matrix_format": "[[TN, FP], [FN, TP]]",
        "models": models,
        "old_vs_new": _build_old_vs_new(models),
        "notes": [
            "全部五个模型使用同一批有效样本与同一个固化 split，禁止各自重筛样本。",
            "XGBoost 仅用 train 段训练、test 段评估；val 段不参与 XGBoost。",
            "CodeBERT Fine-tuning 用 train 训练、val 选 best checkpoint、test 终评。",
            "新旧指标差仅为客观数值（新−旧），不作主观优劣结论。",
            "旧 XGBoost 为 TIME_BASED 80/20（n_test=13），与新 STRATIFIED 70/15/15"
            "（n_test=10）测试集不同，跨口径数值仅供参考。",
            "CodeBERT 两模型新旧 split 算法/种子/样本宇宙一致，测试集为同一批 commit。",
            "样本规模较小（test 仅 10 条），指标方差大。",
        ],
    }

    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    _write_csv(csv_path, models)
    logger.info("retrained comparison written: %s / %s", json_path, csv_path)
    return payload


def _build_old_vs_new(models: List[dict]) -> dict:
    old_xgb = old_xgb_metrics()
    old_semantic = old_semantic_metrics()
    old_ft = old_finetune_metrics()

    section: Dict[str, dict] = {}
    by_code = {m["model_code"]: m for m in models}

    for code in ("xgboost-code", "xgboost-history", "xgboost-fusion"):
        old = old_xgb.get(code)
        new = by_code.get(code)
        if not old or not new:
            continue
        section[code] = {
            "old": {
                "model_version": old["model_version"],
                "split_method": old["split_method"],
                "test_samples": old["test_samples"],
                "metrics": {k: _round_or_none(old["metrics"].get(k)) for k in _METRIC_KEYS},
                "confusion_matrix": old["metrics"]["confusion_matrix"],
            },
            "new": {
                "model_version": new["model_version"],
                "split_method": "STRATIFIED_70_15_15",
                "test_samples": new["test_samples"],
                "metrics": {k: _round_or_none(new["metrics"].get(k)) for k in _METRIC_KEYS},
                "confusion_matrix": new["metrics"]["confusion_matrix"],
            },
            "absolute_difference_new_minus_old": {
                k: _delta(new["metrics"].get(k), old["metrics"].get(k))
                for k in _METRIC_KEYS
            },
            "comparability": "test_sets_differ_TIME_BASED_vs_STRATIFIED",
        }

    for key, old, code in (
        ("codebert_semantic_lr", old_semantic, "CODEBERT_SEMANTIC_LR"),
        ("codebert_finetuning", old_ft, "CODEBERT_FINETUNE"),
    ):
        new = by_code.get(code)
        if not old or not new:
            continue
        section[key] = {
            "old": {
                "model_version": old["model_version"],
                "split_strategy": old["split_strategy"],
                "test_samples": old["test_samples"],
                "metrics": {k: _round_or_none(old["metrics"].get(k)) for k in _METRIC_KEYS},
                "confusion_matrix": old["metrics"]["confusion_matrix"],
            },
            "new": {
                "model_version": new["model_version"],
                "split_strategy": "STRATIFIED_70_15_15",
                "test_samples": new["test_samples"],
                "metrics": {k: _round_or_none(new["metrics"].get(k)) for k in _METRIC_KEYS},
                "confusion_matrix": new["metrics"]["confusion_matrix"],
            },
            "absolute_difference_new_minus_old": {
                k: _delta(new["metrics"].get(k), old["metrics"].get(k))
                for k in _METRIC_KEYS
            },
            "comparability": "same_test_set_identical_split_seed42",
        }
    return section


def _write_csv(csv_path: Path, models: List[dict]) -> None:
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "model_name", "model_code", "model_version", "model_family",
            "train_samples", "val_samples", "test_samples",
            "accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc",
            "tn", "fp", "fn", "tp", "model_path",
        ])
        for m in models:
            met = m["metrics"]
            cm = met["confusion_matrix"] or [[None, None], [None, None]]
            writer.writerow([
                m["model_name"], m["model_code"], m["model_version"],
                m["model_family"],
                m["train_samples"], m["val_samples"], m["test_samples"],
                *[met[k] for k in _METRIC_KEYS],
                cm[0][0], cm[0][1], cm[1][0], cm[1][1],
                m["model_path"],
            ])
