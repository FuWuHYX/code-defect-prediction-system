"""代码特征 + 变更行为特征提取接口。

POST /api/engine/features/extract
Engine 不连接 MySQL；数据库读写由 Spring Boot 负责。
失败统一返回 HTTP 200 + body code=500 + 错误原因，不抛异常使进程崩溃。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.feature.feature_extractor import FeatureExtractError, extract_features
from app.schemas.common import ApiResponse
from app.schemas.feature_schema import FeatureExtractRequest, FeatureExtractResult

router = APIRouter()
logger = get_logger(__name__)


@router.post("/extract", response_model=ApiResponse[FeatureExtractResult],
             summary="提取 Commit 代码特征与变更行为特征")
def extract(request: FeatureExtractRequest) -> ApiResponse[FeatureExtractResult]:
    try:
        result = extract_features(
            local_path=request.local_path,
            commit_hash=request.commit_hash,
            feature_version=request.feature_version,
            commit_id=request.commit_id,
        )
        return ApiResponse(data=result)
    except FeatureExtractError as e:
        logger.warning("feature extract failed commit=%s reason=%s",
                       request.commit_hash, e)
        return ApiResponse(code=500, message=f"feature extract failed: {e}",
                           data=FeatureExtractResult(
                               commit_hash=request.commit_hash,
                               feature_version=request.feature_version,
                           ))
