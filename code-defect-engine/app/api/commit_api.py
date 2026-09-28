"""Git Commit 历史解析接口。

POST /api/engine/commits/parse
由 Spring Boot 后端调用，本服务使用 GitPython 读取本地仓库 Commit 历史。
失败统一返回 code=500（HTTP 不抛 5xx），保证 FastAPI 进程不崩溃。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.git import commit_parser
from app.schemas.common import ApiResponse
from app.schemas.commit_schema import CommitParseRequest, CommitParseResult

router = APIRouter()
logger = get_logger(__name__)


@router.post("/parse", summary="解析本地仓库 Commit 历史")
def parse_commits(request: CommitParseRequest) -> ApiResponse[CommitParseResult]:
    """按时间倒序读取指定分支最近 limit 条 Commit 基础信息。"""
    logger.info(
        "commit parse requested project_id=%s branch=%s limit=%s path=%s",
        request.project_id, request.branch, request.limit, request.local_path,
    )
    try:
        result = commit_parser.parse_commits(
            project_id=request.project_id,
            local_path=request.local_path,
            branch=request.branch,
            limit=request.limit,
        )
        return ApiResponse(data=result)
    except Exception as e:  # noqa: BLE001 - 统一降级，保证 FastAPI 进程不崩溃
        logger.warning("commit parse failed project_id=%s: %s", request.project_id, e)
        # data 返回空结果，具体错误原因通过 message 透传给 Spring Boot
        return ApiResponse(
            code=500,
            message=f"commit parse failed: {e}",
            data=CommitParseResult(total=0, commits=[]),
        )
