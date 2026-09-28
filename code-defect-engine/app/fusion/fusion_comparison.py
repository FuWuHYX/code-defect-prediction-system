"""七模型统一客观对比：results/final_fusion_comparison.{json,csv}。

前五个模型直接读取 results/retrained_model_comparison.json（同一固化
split 的产物），追加 Final Fusion-LR / Final Fusion-XGBoost 两行；
指标口径统一为 Accuracy/Precision/Recall/F1/ROC-AUC/PR-AUC +
[[TN,FP],[FN,TP]] 混淆矩阵。

只做客观数值并列，不写任何主观“最佳模型”结论；两个 Fusion 模型与其
15 维 / 768 维子集模型同 test 段，数值可直接对照。
"""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import List

from app.core.logger import get_logger
from app.fusion.fusion_config import (
    FEATURE_LAYOUT,
    FINAL_FUSION_COMPARISON_CSV,
    FINAL_FUSION_COMPARISON_JSON,
    FUSION_DIM,
    RETRAINED_COMPARISON_JSON,
)

logger = get_logger(__name__)

_METRIC_KEYS = ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc")
_CSV_HEADER = [
    "model_name", "model_code", "model_version", "model_family",
    "input_features", "train_samples", "val_samples", "test_samples",
    "accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc",
    "tn", "fp", "fn", "tp", "model_path",
]

_FAMILY_INPUT = {
    "xgboost-code": "JIT-Code(5)",
    "xgboost-history": "JIT-History(10)",
    "xgboost-fusion": "JIT(15)",
    "CODEBERT_SEMANTIC_LR": "CodeBERT-CLS(768)",
    "CODEBERT_FINETUNE": "CodeBERT-Tokenizer",
    "FINAL_FUSION_LR": FEATURE_LAYOUT,
    "FINAL_FUSION_XGBOOST": FEATURE_LAYOUT,
}


def _load_five_models(path: Path) -> dict:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"缺少五模型对比文件：{path}，请先完成统一重训练阶段"
        )
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    if not payload.get("same_unified_test_set"):
        logger.warning("五模型对比文件标记 same_unified_test_set=False，请注意口径")
    return payload


def _fusion_row(rec) -> dict:
    return {
        "model_name": rec.model_name,
        "model_code": rec.model_code,
        "model_version": rec.version,
        "model_family": "Final-Fusion",
        "input_features": FEATURE_LAYOUT,
        "train_samples": rec.train_samples,
        "val_samples": rec.val_samples,
        "test_samples": rec.test_samples,
        "val_used_for_training": False,
        "metrics": rec.metrics,
        "model_path": rec.model_path,
    }


def _attach_input_features(row: dict) -> dict:
    row = dict(row)
    row["input_features"] = _FAMILY_INPUT.get(row["model_code"], "")
    return row


def build_final_fusion_comparison(
    lr_rec,
    xgb_rec,
    *,
    five_model_json: Path = RETRAINED_COMPARISON_JSON,
    json_path: Path = FINAL_FUSION_COMPARISON_JSON,
    csv_path: Path = FINAL_FUSION_COMPARISON_CSV,
) -> dict:
    """生成七模型对比 JSON / CSV，返回 payload。"""
    five = _load_five_models(five_model_json)
    models: List[dict] = [
        _attach_input_features(m) for m in five["models"]
    ]
    models.append(_fusion_row(lr_rec))
    models.append(_fusion_row(xgb_rec))

    test_ids = five.get("test_commit_ids", [])
    n_test = len(test_ids)
    same_test = all(m["test_samples"] == n_test for m in models)

    payload = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "split_source": "results/final_experiment_split.json",
        "split_strategy": five.get("split_strategy"),
        "random_seed": five.get("random_seed"),
        "label_distribution": five.get("label_distribution"),
        "same_unified_test_set": same_test,
        "test_commit_ids": test_ids,
        "metric_keys": list(_METRIC_KEYS),
        "confusion_matrix_format": "[[TN, FP], [FN, TP]]",
        "fusion_feature_dim": FUSION_DIM,
        "models": models,
        "notes": [
            "七个模型使用同一批有效样本与同一个固化 split，禁止各自重筛样本。",
            "XGBoost 三组仅用 train 训练；val 不参与 XGBoost 训练。",
            "Final Fusion 两模型输入为 15 维 JIT + 768 维 CodeBERT CLS = 783 维；"
            "LR 的 StandardScaler 只 fit train，XGBoost 直接使用原始尺度。",
            "CodeBERT Fine-tuning 用 train 训练、val 选 best checkpoint、test 终评。",
            "本表仅并列客观数值，不作任何主观最佳模型结论。",
            "样本规模较小（test 仅 10 条），指标方差大。",
        ],
    }

    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    _write_csv(csv_path, models)
    logger.info(
        "final fusion comparison written: %s / %s (models=%d)",
        json_path, csv_path, len(models),
    )
    return payload


def _write_csv(csv_path: Path, models: List[dict]) -> None:
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(_CSV_HEADER)
        for m in models:
            met = m["metrics"]
            cm = met.get("confusion_matrix") or [[None, None], [None, None]]
            writer.writerow([
                m["model_name"], m["model_code"], m["model_version"],
                m["model_family"], m.get("input_features", ""),
                m["train_samples"], m["val_samples"], m["test_samples"],
                *[met.get(k) for k in _METRIC_KEYS],
                cm[0][0], cm[0][1], cm[1][0], cm[1][1],
                m["model_path"],
            ])
