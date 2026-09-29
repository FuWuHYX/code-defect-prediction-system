"""模型分析内部接口：阈值-混淆指标模拟 + 全局 SHAP 汇总。

挂载于 /internal 前缀（X-Engine-Token 鉴权）：
    GET /internal/analysis/confusion?projectId=&modelId=&threshold=
    GET /internal/analysis/global-shap?projectId=&modelId=&topN=&onlyLabeled=

只读业务库：
- 基于每个 commit 最近一次 SUCCESS 预测的 defect_probability 与真实 defect_label
  重算不同阈值下的混淆矩阵（不重新推理、不改 prediction_result.threshold_value）；
- 全局 SHAP 按特征聚合 shap_result（平均绝对贡献 / 有向均值 / 正向占比）。
"""

from typing import List, Optional

from fastapi import APIRouter, Query

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.schemas.common import ApiResponse

router = APIRouter()
logger = get_logger(__name__)

# 阈值曲线采样点（含默认阈值 0.5）
CURVE_THRESHOLDS = [round(0.05 * i, 2) for i in range(1, 20)]


def _metrics(rows, threshold: float) -> dict:
    tp = fp = tn = fn = 0
    for prob, label in rows:
        predicted_positive = float(prob) >= threshold
        actual_positive = int(label) == 1
        if predicted_positive and actual_positive:
            tp += 1
        elif predicted_positive and not actual_positive:
            fp += 1
        elif not predicted_positive and actual_positive:
            fn += 1
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    specificity = tn / (tn + fp) if (tn + fp) else 0.0
    accuracy = (tp + tn) / (tp + fp + tn + fn) if (tp + fp + tn + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if (precision + recall) else 0.0)
    total = tp + fp + tn + fn
    return {
        "threshold": threshold,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "specificity": round(specificity, 4),
        "accuracy": round(accuracy, 4),
        "f1": round(f1, 4),
        "predictedPositive": tp + fp,
        "predictedPositiveRate": round((tp + fp) / total, 4) if total else 0.0,
    }


@router.get("/analysis/confusion", summary="阈值-混淆矩阵模拟（只读）")
def confusion_metrics(
    projectId: int = Query(..., gt=0),
    modelId: Optional[int] = Query(None, gt=0),
    threshold: float = Query(0.5, ge=0.01, le=0.99),
) -> ApiResponse:
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM project WHERE id = %s AND is_deleted = 0",
                (projectId,),
            )
            if cur.fetchone() is None:
                return ApiResponse(code=404,
                                   message=f"项目不存在：id={projectId}")

            sql = (
                "SELECT pr.defect_probability AS p, c.defect_label AS label "
                "FROM prediction_result pr "
                "JOIN (SELECT commit_id, MAX(id) AS max_id FROM prediction_result "
                "      WHERE prediction_status = 'SUCCESS' GROUP BY commit_id) t "
                "  ON t.max_id = pr.id "
                "JOIN commit_info c ON c.id = pr.commit_id "
                "WHERE c.is_deleted = 0 AND c.project_id = %s "
                "AND c.defect_label IS NOT NULL"
            )
            params: tuple = (projectId,)
            if modelId is not None:
                sql += " AND pr.model_id = %s"
                params = (projectId, modelId)
            cur.execute(sql, params)
            rows = [(r["p"], r["label"]) for r in cur.fetchall()]
    finally:
        conn.close()

    if not rows:
        return ApiResponse(
            code=404,
            message="该项目缺少可用于评估的样本（需要已标注提交且存在 SUCCESS 预测）",
        )

    positives = sum(1 for _, label in rows if int(label) == 1)
    curve = [_metrics(rows, t) for t in CURVE_THRESHOLDS]
    current = _metrics(rows, round(threshold, 2))
    return ApiResponse(data={
        "projectId": projectId,
        "modelId": modelId,
        "sampleCount": len(rows),
        "positiveCount": positives,
        "negativeCount": len(rows) - positives,
        "currentThreshold": round(threshold, 2),
        "current": current,
        "curve": curve,
    })


@router.get("/analysis/global-shap", summary="全局 SHAP 特征贡献汇总")
def global_shap(
    projectId: int = Query(..., gt=0),
    modelId: Optional[int] = Query(None, gt=0),
    topN: int = Query(16, ge=1, le=64),
    onlyLabeled: bool = Query(True, description="是否仅统计有真实标签的提交"),
) -> ApiResponse:
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM project WHERE id = %s AND is_deleted = 0",
                (projectId,),
            )
            if cur.fetchone() is None:
                return ApiResponse(code=404,
                                   message=f"项目不存在：id={projectId}")

            sql = (
                "SELECT s.feature_name AS featureName, "
                "       MAX(s.feature_display_name) AS displayName, "
                "       COUNT(*) AS sampleCount, "
                "       AVG(ABS(s.shap_value)) AS meanAbs, "
                "       AVG(s.shap_value) AS meanSigned, "
                "       SUM(CASE WHEN s.shap_value > 0 THEN 1 ELSE 0 END) "
                "         / COUNT(*) AS positiveRatio "
                "FROM shap_result s "
                "JOIN prediction_result p ON p.id = s.prediction_id "
                "JOIN (SELECT commit_id, MAX(id) AS max_id FROM prediction_result "
                "      WHERE prediction_status = 'SUCCESS' GROUP BY commit_id) t "
                "  ON t.max_id = p.id "
                "JOIN commit_info c ON c.id = p.commit_id "
                "WHERE c.is_deleted = 0 AND c.project_id = %s"
            )
            params: tuple = (projectId,)
            if modelId is not None:
                sql += " AND p.model_id = %s"
                params += (modelId,)
            if onlyLabeled:
                sql += " AND c.defect_label IS NOT NULL"
            sql += (
                " GROUP BY s.feature_name ORDER BY meanAbs DESC LIMIT %s"
            )
            params += (int(topN),)
            cur.execute(sql, params)
            rows = list(cur.fetchall())

            # 覆盖的提交数（去重），用于提示样本规模可信度
            cnt_sql = (
                "SELECT COUNT(DISTINCT c.id) AS n FROM commit_info c "
                "JOIN prediction_result pr ON pr.commit_id = c.id "
                "JOIN (SELECT commit_id, MAX(id) AS max_id FROM prediction_result "
                "      WHERE prediction_status = 'SUCCESS' GROUP BY commit_id) t "
                "  ON t.max_id = pr.id "
                "WHERE c.is_deleted = 0 AND c.project_id = %s"
            )
            cnt_params: tuple = (projectId,)
            if onlyLabeled:
                cnt_sql += " AND c.defect_label IS NOT NULL"
            cur.execute(cnt_sql, cnt_params)
            commit_count = int((cur.fetchone() or {}).get("n", 0))
    finally:
        conn.close()

    if not rows:
        return ApiResponse(
            code=404,
            message="该项目暂无可用 SHAP 数据（需要先对提交执行融合预测）",
        )

    features = [{
        "featureName": r["featureName"],
        "displayName": r.get("displayName") or r["featureName"],
        "sampleCount": int(r["sampleCount"]),
        "meanAbs": round(float(r["meanAbs"] or 0.0), 6),
        "meanSigned": round(float(r["meanSigned"] or 0.0), 6),
        "positiveRatio": round(float(r["positiveRatio"] or 0.0), 4),
    } for r in rows]
    return ApiResponse(data={
        "projectId": projectId,
        "modelId": modelId,
        "commitCount": commit_count,
        "onlyLabeled": onlyLabeled,
        "features": features,
    })
