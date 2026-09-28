"""模型评估器。

计算 Accuracy / Precision / Recall / F1 / ROC-AUC / PR-AUC / 混淆矩阵。
测试集只有单一类别等无法计算的指标返回 None，绝不允许崩溃。
"""

from typing import Optional

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from app.core.logger import get_logger
from app.schemas.model_schema import EvaluationMetrics

logger = get_logger(__name__)


def evaluate(model, X_test: np.ndarray, y_test: np.ndarray) -> EvaluationMetrics:
    """在测试集上评估模型。

    - 二分类概率取正类（缺陷=1）列
    - ROC-AUC / PR-AUC 依赖测试集同时存在两个类别，缺失时为 None 并附说明
    - precision/recall/f1 使用 zero_division=0，避免除零告警干扰
    """
    y_true = np.asarray(y_test).astype(int)
    y_pred = np.asarray(model.predict(X_test)).astype(int)

    note: Optional[str] = None
    classes = np.unique(y_true)
    if len(classes) < 2:
        note = f"测试集仅包含单一类别（{classes.tolist()}），ROC-AUC / PR-AUC 无法计算"

    roc_auc: Optional[float] = None
    pr_auc: Optional[float] = None
    if len(classes) == 2:
        proba = model.predict_proba(X_test)[:, 1]
        try:
            roc_auc = float(roc_auc_score(y_true, proba))
        except ValueError as e:
            logger.warning("roc-auc computation failed: %s", e)
        try:
            pr_auc = float(average_precision_score(y_true, proba))
        except ValueError as e:
            logger.warning("pr-auc computation failed: %s", e)

    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])

    metrics = EvaluationMetrics(
        accuracy=float(accuracy_score(y_true, y_pred)),
        precision=float(precision_score(y_true, y_pred, zero_division=0)),
        recall=float(recall_score(y_true, y_pred, zero_division=0)),
        f1=float(f1_score(y_true, y_pred, zero_division=0)),
        roc_auc=roc_auc,
        pr_auc=pr_auc,
        confusion_matrix=cm.tolist(),
        metric_note=note,
    )
    logger.info(
        "model evaluated: test_samples=%d accuracy=%.4f precision=%.4f recall=%.4f "
        "f1=%.4f roc_auc=%s pr_auc=%s",
        len(y_true),
        metrics.accuracy or 0.0, metrics.precision or 0.0,
        metrics.recall or 0.0, metrics.f1 or 0.0,
        f"{roc_auc:.4f}" if roc_auc is not None else "N/A",
        f"{pr_auc:.4f}" if pr_auc is not None else "N/A",
    )
    return metrics
