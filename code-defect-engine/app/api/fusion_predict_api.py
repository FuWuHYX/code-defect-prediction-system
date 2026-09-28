"""在线 Final Fusion 预测接口。

POST /api/engine/predict/{commit_id}?top_n=10

与既有端点一致：业务失败 HTTP 仍为 200，body 为 ApiResponse(code=500,
errorCode=可枚举错误码, message=实际错误原因, data=null)；
SHAP 失败不影响预测成功（data.shap.status=FAILED）。
"""

from fastapi import APIRouter, Query

from app.core.logger import get_logger
from app.fusion.fusion_predictor import FusionInferenceError
from app.fusion.online_predict import DEFAULT_TOP_N, MAX_TOP_N, execute_online_prediction
from app.schemas.common import ApiResponse
from app.schemas.fusion_predict_schema import FusionOnlinePredictResponse

router = APIRouter()
logger = get_logger(__name__)


@router.post(
    "/predict/{commit_id}",
    response_model=ApiResponse[FusionOnlinePredictResponse],
    summary="Final Fusion 在线缺陷预测（含 SHAP 解释）",
)
def predict_fusion(
    commit_id: int,
    top_n: int = Query(default=DEFAULT_TOP_N, ge=1, le=MAX_TOP_N),
) -> ApiResponse[FusionOnlinePredictResponse]:
    """对单个 commit 执行 783 维 Final Fusion 预测 + SHAP 解释。"""
    logger.info("online fusion predict request commit_id=%s top_n=%s",
                commit_id, top_n)
    try:
        data = execute_online_prediction(commit_id, top_n=top_n)
    except FusionInferenceError as e:
        logger.warning(
            "online fusion predict failed commit_id=%s code=%s msg=%s",
            commit_id, e.error_code, e,
        )
        return ApiResponse(
            code=500,
            message=str(e),
            data=None,
            error_code=e.error_code,
        )
    except Exception as e:
        logger.exception("online fusion predict error commit_id=%s", commit_id)
        return ApiResponse(
            code=500,
            message=f"预测失败：{e}",
            data=None,
            error_code="INTERNAL_ERROR",
        )

    logger.info(
        "online fusion predict ok commit_id=%s model=%s/%s label=%s p=%.4f risk=%s shap=%s",
        commit_id, data.model_code, data.model_version,
        data.prediction_label, data.defect_probability, data.risk_level,
        data.shap.status if data.shap else "NONE",
    )
    return ApiResponse(data=data)
