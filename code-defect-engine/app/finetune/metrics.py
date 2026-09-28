"""分类指标与风险等级。

指标：Accuracy / Precision / Recall / F1 / ROC-AUC / PR-AUC / 混淆矩阵。
ROC-AUC / PR-AUC 在只出现单一类别时返回 None（不伪造数值）。
"""

from typing import Dict, List, Optional, Sequence

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from app.finetune.finetune_config import RISK_HIGH_THRESHOLD, RISK_LOW_THRESHOLD


def risk_level(
    probability: float,
    low: float = RISK_LOW_THRESHOLD,
    high: float = RISK_HIGH_THRESHOLD,
) -> str:
    """按缺陷概率划分风险：[0,low) LOW / [low,high) MEDIUM / [high,1] HIGH。"""
    p = float(probability)
    if p < low:
        return "LOW"
    if p < high:
        return "MEDIUM"
    return "HIGH"


def compute_classification_metrics(
    y_true: Sequence[int],
    y_pred: Sequence[int],
    defect_probs: Optional[Sequence[float]] = None,
) -> Dict[str, object]:
    """计算二分类全套指标（正类=1=defect）。"""
    y_true = np.asarray(y_true, dtype=int)
    y_pred = np.asarray(y_pred, dtype=int)

    metrics: Dict[str, object] = {
        "accuracy": float((y_true == y_pred).mean()) if len(y_true) else None,
        "precision": float(
            precision_score(y_true, y_pred, pos_label=1, zero_division=0)
        ),
        "recall": float(recall_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "support": int(len(y_true)),
        "positive": int((y_true == 1).sum()),
        "negative": int((y_true == 0).sum()),
    }

    if defect_probs is not None and len(np.unique(y_true)) == 2:
        probs = np.asarray(defect_probs, dtype=float)
        metrics["roc_auc"] = float(roc_auc_score(y_true, probs))
        metrics["pr_auc"] = float(average_precision_score(y_true, probs))
    else:
        # 需要同时存在正负两类，AUC 才有定义
        metrics["roc_auc"] = None
        metrics["pr_auc"] = None

    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = cm.ravel()
    metrics["confusion_matrix"] = {
        "tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp),
    }
    return metrics
