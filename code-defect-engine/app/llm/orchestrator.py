"""LLM 风险解释编排（FastAPI 端点的薄业务层，全程只读业务库）。

流程：
    复用在线预测编排得到 Final Fusion 预测 + SHAP（同一模型，结论一致）
    → 读取 Commit Message 与裁剪后 Diff
    → 构造受约束 Prompt
    → LLMClient 调用大模型（低温 JSON 模式）
    → 健壮解析为六段产物
    → LlmExplainResponse

LLM 不参与分类：本模块不产出也不修改 label/probability/riskLevel。
任何 LLM 失败抛 LlmError（带 error_code），由调用方落 FAILED 状态，
不影响已存在的 prediction_result 预测字段。
"""

import time
from typing import Callable, Optional

from app.core.config import settings
from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.fusion.fusion_predictor import FusionInferenceError
from app.fusion.online_predict import (
    DEFAULT_TOP_N,
    MAX_TOP_N,
    execute_online_prediction,
)
from app.llm import explanation_cache
from app.llm.base import LLMClient
from app.llm.commit_context import load_commit_context
from app.llm.errors import LlmError
from app.llm.factory import build_llm_client
from app.llm.json_parser import parse_llm_json
from app.llm.prompt_builder import build_messages
from app.llm.shap_context import format_shap_context
from app.schemas.llm_explain_schema import LlmExplainResponse

logger = get_logger(__name__)


def execute_llm_explanation(
    commit_id: int,
    top_n: int = DEFAULT_TOP_N,
    *,
    conn=None,
    llm_client: Optional[LLMClient] = None,
    prediction_func: Callable = execute_online_prediction,
    use_cache: bool = True,
    force_refresh: bool = False,
) -> LlmExplainResponse:
    """执行一次 LLM 风险解释。

    预测/SHAP 失败抛 FusionInferenceError；LLM 调用/解析失败抛 LlmError。
    prediction_func / llm_client 可注入，便于单测脱离真实模型与网络。

    use_cache=True 时，按 (commit, 模型, top_n, Prompt 版本) 复用历史解释，
    命中则不调用 LLM；force_refresh=True 跳过读取并覆盖写回缓存。
    """
    if not isinstance(top_n, int) or not (1 <= top_n <= MAX_TOP_N):
        raise FusionInferenceError(
            f"top_n 必须为 1~{MAX_TOP_N} 的整数，实际：{top_n}",
            error_code="INVALID_ARGUMENT",
        )

    own_conn = None
    if conn is None:
        own_conn = connect_db()
        conn = own_conn
    try:
        # 1. Final Fusion 预测 + SHAP（复用既有在线编排，保证与落库结论同源）
        prediction = prediction_func(commit_id, top_n, conn=conn)

        # 2. Commit Message + 裁剪 Diff
        commit_ctx = load_commit_context(
            conn,
            commit_id,
            max_diff_chars=settings.LLM_MAX_DIFF_CHARS,
            max_file_chars=settings.LLM_MAX_FILE_CHARS,
        )

        # 2.5 缓存命中：同 commit/模型/top_n/Prompt 版本直接复用，不调 LLM
        if use_cache and not force_refresh:
            cached = explanation_cache.load(
                commit_id, prediction.model_id, top_n)
            if cached is not None:
                logger.info(
                    "LLM explanation cache hit commit_id=%s model_id=%s "
                    "top_n=%s cached_at=%s",
                    commit_id, prediction.model_id, top_n, cached.cached_at,
                )
                return cached

        # 3. Prompt
        shap_block = format_shap_context(prediction, top_n)
        messages = build_messages(commit=commit_ctx, prediction_block=shap_block)

        client = llm_client or build_llm_client()

        # 4. 调用 LLM
        t0 = time.perf_counter()
        raw = client.generate(
            messages,
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.LLM_MAX_TOKENS,
        )
        inference_time_ms = int(round((time.perf_counter() - t0) * 1000))

        # 5. 解析稳定 JSON（失败抛 LLM_JSON_PARSE_ERROR）
        parsed = parse_llm_json(raw.content)
    finally:
        if own_conn is not None:
            own_conn.close()

    shap_ok = (
        prediction.shap is not None and prediction.shap.status == "SUCCESS"
    )
    logger.info(
        "LLM explanation ok commit_id=%s provider=%s model=%s elapsed_ms=%d "
        "shap=%s diff_truncated=%s files=%d/%d",
        commit_id, raw.provider, raw.model, inference_time_ms,
        shap_ok, commit_ctx.diff_truncated,
        commit_ctx.included_files, commit_ctx.file_count,
    )

    response = LlmExplainResponse(
        commit_id=prediction.commit_id,
        model_id=prediction.model_id,
        model_code=prediction.model_code,
        model_version=prediction.model_version,
        model_name=prediction.model_name,
        prediction_label=prediction.prediction_label,
        defect_probability=prediction.defect_probability,
        normal_probability=prediction.normal_probability,
        risk_level=prediction.risk_level,
        change_summary=parsed.change_summary,
        risk_reason=parsed.risk_reason,
        defect_type=parsed.defect_type,
        risk_code=parsed.risk_code,
        modify_suggestion=parsed.modify_suggestion,
        test_suggestion=parsed.test_suggestion,
        llm_provider=raw.provider,
        llm_model=raw.model,
        inference_time_ms=inference_time_ms,
        raw_response=raw.content,
        shap_available=shap_ok,
        diff_source=commit_ctx.diff_source,
        diff_truncated=commit_ctx.diff_truncated,
        original_diff_chars=commit_ctx.original_diff_chars,
        included_files=commit_ctx.included_files,
        file_count=commit_ctx.file_count,
        top_n=top_n,
    )

    if use_cache:
        try:
            explanation_cache.save(response, top_n)
        except OSError:
            # 缓存写失败不影响本次解释返回
            logger.warning(
                "LLM explanation cache save failed commit_id=%s", commit_id)

    return response
