"""健康检查接口。"""

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import settings
from app.core.logger import get_logger
from app.schemas.common import ApiResponse

router = APIRouter()
logger = get_logger(__name__)


class HealthData(BaseModel):
    """健康检查数据。"""

    service: str
    status: str
    # LLM 可选增强是否已配置（仅暴露布尔值，绝不回传 Key / BaseURL 等敏感信息）
    llm_configured: bool = False


@router.get("/health", response_model=ApiResponse[HealthData], summary="健康检查")
def health() -> ApiResponse[HealthData]:
    """返回引擎服务健康状态。"""
    logger.info("health check requested")
    return ApiResponse(
        data=HealthData(
            service=settings.SERVICE_CODE,
            status="UP",
            llm_configured=bool((settings.LLM_API_KEY or "").strip()),
        )
    )
