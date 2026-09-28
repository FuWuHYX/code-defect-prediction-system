"""Git 仓库同步接口。

POST /api/engine/repository/sync
由 Spring Boot 后端调用，本服务使用 GitPython 完成 Clone / Pull。
任何同步失败都以统一响应结构返回 code=500 / status=FAILED，不抛 500 栈异常。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.git import repository_service
from app.git.repository_service import RepositorySyncError
from app.schemas.common import ApiResponse
from app.schemas.repository_schema import RepositorySyncData, RepositorySyncRequest

router = APIRouter()
logger = get_logger(__name__)


@router.post("/sync", summary="同步 Git 仓库（Clone / Pull）")
def sync_repository(request: RepositorySyncRequest) -> ApiResponse[RepositorySyncData]:
    """同步指定项目的 Git 仓库并返回 HEAD 信息。"""
    logger.info(
        "repository sync requested project_id=%s branch=%s local_path=%s",
        request.project_id, request.branch, request.local_path,
    )
    try:
        data = repository_service.sync_repository(
            project_id=request.project_id,
            repository_url=request.repository_url,
            branch=request.branch,
            local_path=request.local_path,
        )
        return ApiResponse(data=data)
    except RepositorySyncError as e:
        # 业务错误：message 保持稳定的通用文案，具体原因放 data.error，
        # 并额外携带可枚举错误码（INVALID_REPOSITORY_URL / INVALID_BRANCH /
        # GIT_TIMEOUT / GIT_SYNC_FAILED），调用方按错误码分支处理
        logger.warning(
            "repository sync failed project_id=%s code=%s: %s",
            request.project_id, e.error_code, e,
        )
        return ApiResponse(
            code=500,
            message="repository sync failed",
            error_code=e.error_code,
            data=RepositorySyncData(status="FAILED", error=str(e)),
        )
    except Exception as e:  # noqa: BLE001 - 统一降级，保证 FastAPI 进程不崩溃
        logger.warning("repository sync failed project_id=%s: %s", request.project_id, e)
        return ApiResponse(
            code=500,
            message="repository sync failed",
            error_code="GIT_SYNC_FAILED",
            data=RepositorySyncData(status="FAILED", error=str(e)),
        )
