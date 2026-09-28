"""CodeBERT 语义特征接口。

POST /api/engine/semantic/extract   单/批量 Commit 语义向量提取（Embedding 文件缓存）
POST /api/engine/semantic/train     CodeBERT Embedding → LogisticRegression Baseline

与其它接口一致：业务失败统一返回 HTTP 200 + body code=500 + 中文原因，
不让异常击穿服务；批量提取中单 Commit 失败隔离到 item 级别。
"""

from fastapi import APIRouter

from app.core.config import settings
from app.core.logger import get_logger
from app.schemas.common import ApiResponse
from app.schemas.semantic_schema import (
    SemanticExtractRequest,
    SemanticExtractResult,
    SemanticTrainRequest,
    SemanticTrainResult,
)
from app.semantic import semantic_service

router = APIRouter()
logger = get_logger(__name__)


@router.post("/extract", response_model=ApiResponse[SemanticExtractResult],
             summary="提取 Commit 的 CodeBERT 语义向量（支持批量，带文件缓存）")
def extract(request: SemanticExtractRequest) -> ApiResponse[SemanticExtractResult]:
    batch_size = request.batch_size or settings.CODEBERT_BATCH_SIZE
    try:
        refs = [(c.commit_id, c.commit_hash) for c in request.commits]
        items = semantic_service.extract_embeddings(
            request.local_path, refs,
            batch_size=batch_size, force_refresh=request.force_refresh,
        )
        result = semantic_service.build_extract_result(items, batch_size)
        result.items = [
            semantic_service.to_api_item(it, request.include_embedding) for it in items
        ]
        return ApiResponse(data=result)
    except semantic_service.SemanticServiceError as e:
        logger.warning("semantic extract rejected: reason=%s", e)
        return ApiResponse(code=500, message=str(e), data=_empty_extract_result(batch_size))
    except Exception as e:  # noqa: BLE001 - 兜底，不允许异常击穿 FastAPI
        logger.exception("semantic extract crashed")
        return ApiResponse(code=500, message=f"semantic extract failed: {e}",
                           data=_empty_extract_result(batch_size))


@router.post("/train", response_model=ApiResponse[SemanticTrainResult],
             summary="训练 CodeBERT Semantic Baseline（LogisticRegression）")
def train(request: SemanticTrainRequest) -> ApiResponse[SemanticTrainResult]:
    try:
        result = semantic_service.train_semantic_model(request)
        return ApiResponse(data=result)
    except semantic_service.SemanticServiceError as e:
        logger.warning("semantic train rejected: reason=%s", e)
        return ApiResponse(code=500, message=str(e), data=_empty_train_result(request))
    except Exception as e:  # noqa: BLE001
        logger.exception("semantic train crashed")
        return ApiResponse(code=500, message=f"semantic train failed: {e}",
                           data=_empty_train_result(request))


def _empty_extract_result(batch_size: int) -> SemanticExtractResult:
    return SemanticExtractResult(
        model=settings.CODEBERT_MODEL,
        device="unknown",
        embeddingDim=0,
        maxLength=settings.CODEBERT_MAX_LENGTH,
        batchSize=batch_size,
    )


def _empty_train_result(request: SemanticTrainRequest) -> SemanticTrainResult:
    return SemanticTrainResult(
        model_code=request.model_code,
        model_version=request.model_version,
        split_method=request.split_method,
    )
