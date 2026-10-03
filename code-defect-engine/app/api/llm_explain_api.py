"""LLM 风险解释接口。

POST /api/engine/explain/{commit_id}?top_n=10

与既有端点一致：业务失败 HTTP 仍为 200，body 为 ApiResponse(code=500,
errorCode=可枚举错误码, message=实际错误原因, data=null)。
LLM 不参与分类；本端点只读业务库，不写任何表。
"""

from fastapi import APIRouter, Query

from app.core.logger import get_logger
from app.fusion.fusion_predictor import FusionInferenceError
from app.fusion.online_predict import DEFAULT_TOP_N, MAX_TOP_N
from app.llm.errors import LlmError
from app.llm.orchestrator import execute_llm_explanation
from app.schemas.common import ApiResponse
from app.schemas.llm_explain_schema import LlmExplainResponse

router = APIRouter()
logger = get_logger(__name__)


@router.post(
    "/explain/{commit_id}",
    response_model=ApiResponse[LlmExplainResponse],
    summary="LLM 风险解释（仅解释与建议，不参与最终分类）",
)
def explain_with_llm(
    commit_id: int,
    top_n: int = Query(default=DEFAULT_TOP_N, ge=1, le=MAX_TOP_N),
    refresh: bool = Query(
        default=False,
        description="true 时忽略已缓存解释重新调用 LLM，并覆盖缓存",
    ),
) -> ApiResponse[LlmExplainResponse]:
    """基于 Final Fusion 预测 + SHAP + 实际 Diff 生成六段 LLM 解释。

    生产/演示路径默认开启本地兜底：真实 LLM 不可用（未配置/超时/不可达/
    响应异常/JSON 解析失败）时，用规则兜底仍返回结构完整的解释，
    provider=local-fallback，避免整条链路失败。
    """
    logger.info("LLM explain request commit_id=%s top_n=%s refresh=%s",
                commit_id, top_n, refresh)
    try:
        data = execute_llm_explanation(
            commit_id, top_n=top_n, force_refresh=refresh,
            allow_fallback=True,
        )
    except FusionInferenceError as e:
        logger.warning(
            "LLM explain aborted (fusion) commit_id=%s code=%s msg=%s",
            commit_id, e.error_code, e,
        )
        return ApiResponse(
            code=500, message=str(e), data=None, error_code=e.error_code
        )
    except LlmError as e:
        logger.warning(
            "LLM explain failed commit_id=%s code=%s msg=%s",
            commit_id, e.error_code, e,
        )
        return ApiResponse(
            code=500, message=str(e), data=None, error_code=e.error_code
        )
    except Exception as e:  # noqa: BLE001 - 单请求失败不能拖垮服务
        logger.exception("LLM explain error commit_id=%s", commit_id)
        return ApiResponse(
            code=500,
            message=f"LLM 解释失败：{e}",
            data=None,
            error_code="INTERNAL_ERROR",
        )

    logger.info(
        "LLM explain ok commit_id=%s provider=%s model=%s risk=%s",
        commit_id, data.llm_provider, data.llm_model, data.risk_level,
    )
    return ApiResponse(data=data)
