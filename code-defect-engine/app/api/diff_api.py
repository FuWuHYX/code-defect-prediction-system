"""Git Commit Diff 解析接口。

POST /api/engine/commits/diff
由 Spring Boot 后端调用，本服务使用 GitPython 读取 Commit 相对第一父提交的差异。
失败统一返回 code=500（HTTP 不抛 5xx），保证 FastAPI 进程不崩溃。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.git import diff_parser
from app.schemas.common import ApiResponse
from app.schemas.diff_schema import CommitDiffRequest, CommitDiffResult

router = APIRouter()
logger = get_logger(__name__)


@router.post("/diff", summary="解析 Commit 修改文件与 Git Diff")
def parse_commit_diff(request: CommitDiffRequest) -> ApiResponse[CommitDiffResult]:
    """返回 Commit 级行数 / 文件数统计与每个文件的补丁信息。"""
    logger.info(
        "commit diff requested commit=%s path=%s",
        request.commit_hash, request.local_path,
    )
    try:
        result = diff_parser.parse_commit_diff(
            local_path=request.local_path,
            commit_hash=request.commit_hash,
        )
        return ApiResponse(data=result)
    except Exception as e:  # noqa: BLE001 - 统一降级，保证 FastAPI 进程不崩溃
        logger.warning("commit diff failed commit=%s: %s", request.commit_hash, e)
        return ApiResponse(
            code=500,
            message=f"commit diff failed: {e}",
            data=CommitDiffResult(commitHash=request.commit_hash),
        )
