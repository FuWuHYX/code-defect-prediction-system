"""在线 Final Fusion 预测编排（FastAPI 端点的薄业务层）。

流程：
    解析默认 FUSION 模型（只读 model_info，不硬编码路径）
    → FusionPredictor 装配 783 维并推理（概率严格校验 0~1）
    → FusionExplainer 计算 SHAP（best-effort，失败不影响预测成功）
    → FusionOnlinePredictResponse

不写任何业务库；prediction_result / shap_result 由 Spring Boot 落库。
"""

import time
from typing import Optional

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.fusion.fusion_explainer import FusionExplainer, FusionShapError
from app.fusion.fusion_predictor import FusionPredictor, FusionInferenceError
from app.fusion.model_resolver import resolve_default_fusion_model
from app.schemas.fusion_predict_schema import (
    FeatureContributionSchema,
    FusionOnlinePredictResponse,
    ShapBlockSchema,
)

logger = get_logger(__name__)

DEFAULT_TOP_N = 10
MAX_TOP_N = 15


def _build_shap_block(explanation, top_n: int) -> ShapBlockSchema:
    # 落库需要全部 15 个 JIT 特征贡献（Top N 截断由 Spring 查询接口负责）；
    # top_n 记录请求值用于追踪，top_n 字段为实际返回条数（=15）。
    all_items = explanation.jit_contributions
    return ShapBlockSchema(
        status="SUCCESS",
        explainer_type=explanation.explainer_type,
        value_unit=explanation.value_unit,
        base_value=explanation.base_value,
        prediction_value=explanation.prediction_value,
        defect_probability=explanation.defect_probability,
        top_n=len(all_items),
        jit_contributions=[
            FeatureContributionSchema(**c.to_dict()) for c in all_items
        ],
        semantic_total_contribution=explanation.semantic_total_contribution,
        semantic_abs_contribution=explanation.semantic_abs_contribution,
        semantic_feature=FeatureContributionSchema(
            **explanation.semantic_feature.to_dict()
        ),
    )


def _failed_shap_block(top_n: int, message: str) -> ShapBlockSchema:
    return ShapBlockSchema(
        status="FAILED",
        top_n=0,
        error_code="SHAP_ERROR",
        error_message=message,
    )


def execute_online_prediction(
    commit_id: int,
    top_n: int = DEFAULT_TOP_N,
    *,
    conn=None,
) -> FusionOnlinePredictResponse:
    """执行一次在线预测 + best-effort SHAP。

    预测阶段任何失败抛 FusionInferenceError（带 error_code）；
    SHAP 失败被吞掉并体现在 shap.status=FAILED，不影响预测结果。
    """
    if not isinstance(top_n, int) or not (1 <= top_n <= MAX_TOP_N):
        raise FusionInferenceError(
            f"top_n 必须为 1~{MAX_TOP_N} 的整数，实际：{top_n}",
            error_code="INVALID_ARGUMENT",
        )

    own_conn = None
    if conn is None:
        own_conn = connect_db()
        conn = own_conn
    try:
        resolved = resolve_default_fusion_model(conn)
        predictor = FusionPredictor(
            resolved.kind, model_path=str(resolved.file_path)
        )

        t0 = time.perf_counter()
        pred, X = predictor.predict_with_features(commit_id, conn=conn)
        inference_time_ms = int(round((time.perf_counter() - t0) * 1000))

        # 概率 0~1 已在 predictor._predict_proba 强校验，这里二次防御
        if not (0.0 <= pred.defect_probability <= 1.0):
            raise FusionInferenceError(
                f"缺陷概率越界：{pred.defect_probability}",
                error_code="INVALID_PROBABILITY",
            )

        shap_block: Optional[ShapBlockSchema] = None
        try:
            explainer = FusionExplainer(predictor)
            explanation = explainer.explain(X, pred.defect_probability)
            shap_block = _build_shap_block(explanation, top_n)
        except Exception as e:
            # SHAP 为附加能力：记录结构化失败，预测仍按成功返回
            logger.exception("SHAP 解释失败 commit_id=%s", commit_id)
            shap_block = _failed_shap_block(top_n, str(e))
    finally:
        if own_conn is not None:
            own_conn.close()

    return FusionOnlinePredictResponse(
        commit_id=pred.commit_id,
        model_id=resolved.model_id,
        model_code=resolved.model_code,
        model_version=resolved.model_version,
        model_name=resolved.model_name,
        prediction_label=pred.prediction_label,
        defect_probability=pred.defect_probability,
        normal_probability=pred.normal_probability,
        risk_level=pred.risk_level,
        inference_time_ms=inference_time_ms,
        jit_dim=pred.jit_dim,
        embedding_dim=pred.embedding_dim,
        fusion_dim=pred.fusion_dim,
        diff_source=pred.diff_source,
        embedding_cache_hit=pred.embedding_cache_hit,
        sanitized_jit_cells=pred.sanitized_jit_cells,
        shap=shap_block,
    )
