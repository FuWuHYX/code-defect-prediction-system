"""模型训练接口。

POST /api/engine/models/train
Spring Boot 查询 commit_info(已标注) + feature_data 组装样本后调用本接口。
失败统一返回 HTTP 200 + body code=500 + 错误原因，不使进程崩溃。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.model.model_service import ModelTrainError, train_model
from app.schemas.common import ApiResponse
from app.schemas.model_schema import ModelTrainApiRequest, ModelTrainResult

router = APIRouter()
logger = get_logger(__name__)


@router.post("/train", response_model=ApiResponse[ModelTrainResult],
             summary="训练 XGBoost Baseline 缺陷预测模型")
def train(request: ModelTrainApiRequest) -> ApiResponse[ModelTrainResult]:
    try:
        result = train_model(request.to_train_request(), request.samples)
        return ApiResponse(data=result)
    except ModelTrainError as e:
        logger.warning("model train rejected: model_code=%s reason=%s",
                       request.model_code, e)
        return ApiResponse(code=500, message=str(e), data=_empty_result(request))
    except Exception as e:  # noqa: BLE001
        logger.exception("model train crashed: model_code=%s", request.model_code)
        return ApiResponse(code=500, message=f"model train failed: {e}",
                           data=_empty_result(request))


def _empty_result(request: ModelTrainApiRequest) -> ModelTrainResult:
    """失败时的骨架结果，保证响应结构稳定。"""
    return ModelTrainResult(
        model_code=request.model_code,
        feature_version=request.feature_version,
        model_version=request.model_version,
    )
