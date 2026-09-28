"""缺陷预测占位接口。

当前阶段返回模拟预测结果，不加载真实 XGBoost / CodeBERT / 融合模型。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.schemas.common import ApiResponse
from app.schemas.prediction_schema import PredictionRequest, PredictionResponse

router = APIRouter()
logger = get_logger(__name__)


@router.post("/predict", response_model=ApiResponse[PredictionResponse], summary="缺陷预测（模拟）")
def predict(request: PredictionRequest) -> ApiResponse[PredictionResponse]:
    """接收 Commit 与模型信息并返回模拟预测结果。"""
    logger.info(
        "prediction requested: commit_hash=%s, model=%s",
        request.commit_hash,
        request.model_code,
    )

    # 固定的模拟概率值，便于前端联调
    defect_probability = 0.72
    prediction_label = 1 if defect_probability >= request.threshold else 0
    risk_level = "HIGH" if defect_probability >= 0.7 else (
        "MEDIUM" if defect_probability >= 0.4 else "LOW"
    )

    response = PredictionResponse(
        commit_hash=request.commit_hash,
        model_code=request.model_code,
        prediction_label=prediction_label,
        defect_probability=defect_probability,
        normal_probability=round(1.0 - defect_probability, 6),
        risk_level=risk_level,
        threshold_value=request.threshold,
        inference_time_ms=38,
    )
    return ApiResponse(data=response)
