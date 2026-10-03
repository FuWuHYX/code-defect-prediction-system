"""LLM 风险解释阶段测试。

覆盖：
- JSON 解析：合法 JSON / markdown 围栏清洗 / 前后散文 / 字段缺失 /
  非法 JSON / 数组元素类型错误 / 空内容 / 空元素清洗
- Diff 裁剪：增删行骨架保留、上下文行丢弃、单文件截断、总量截断、
  无文本 Diff 占位
- SHAP 上下文：Top JIT + 语义聚合可读、不含 embedding_x、SHAP 缺失降级
- LLMClient：成功 / 超时 / HTTP 500 / 响应结构异常 / 缺 key
- 编排：成功六字段、预测失败透传、SHAP 失败不阻塞、JSON 解析失败、
  超时透传、Prompt 事实约束、未配置 key
- HTTP：POST /api/engine/explain/{id} 成功协议、errorCode 信封、422
"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.llm.base import ChatMessage, LlmRawResponse
from app.llm.commit_context import load_commit_context
from app.llm.errors import (
    LlmConfigError,
    LlmHttpError,
    LlmJsonParseError,
    LlmResponseError,
    LlmTimeoutError,
)
from app.llm.fallback import build_fallback_segments
from app.llm.json_parser import parse_llm_json, strip_code_fence
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.orchestrator import execute_llm_explanation
from app.llm.shap_context import format_shap_context
from app.fusion.fusion_predictor import FusionInferenceError
from app.schemas.fusion_predict_schema import (
    FeatureContributionSchema,
    FusionOnlinePredictResponse,
    ShapBlockSchema,
)
from main import app


@pytest.fixture(autouse=True)
def _isolated_llm_cache(tmp_path, monkeypatch):
    """每个用例隔离 LLM 解释缓存，避免命中磁盘缓存改变 LLM 调用次数。"""
    from app.llm import explanation_cache
    monkeypatch.setattr(explanation_cache, "CACHE_DIR",
                        tmp_path / "llm_cache")


VALID_LLM_JSON = {
    "changeSummary": "本次变更重构了用户服务的下单校验逻辑。",
    "riskReason": "结合 SHAP 与 Diff，新增分支较多，可能存在边界条件未覆盖风险。",
    "defectType": ["边界条件", "空指针"],
    "riskCode": ["service/order.py: if user is None 分支缺少提前返回"],
    "modifySuggestion": ["在 service/order.py 入口补充 user 为空的防御性返回。"],
    "testSuggestion": ["补充 user=None 与库存为 0 的单元测试。"],
}


# ---------------------------------------------------------------
# JSON 解析
# ---------------------------------------------------------------

def test_parse_plain_json_ok():
    out = parse_llm_json(json.dumps(VALID_LLM_JSON, ensure_ascii=False))
    assert out.change_summary.startswith("本次变更")
    assert out.defect_type == ["边界条件", "空指针"]
    assert len(out.modify_suggestion) == 1
    assert out.to_dict()["riskCode"][0].startswith("service/order.py")


def test_parse_strips_markdown_fence():
    raw = "```json\n" + json.dumps(VALID_LLM_JSON, ensure_ascii=False) + "\n```"
    out = parse_llm_json(raw)
    assert out.risk_reason.startswith("结合 SHAP")


def test_parse_strips_plain_fence_and_prose():
    raw = ("好的，分析结果如下：\n```\n"
           + json.dumps(VALID_LLM_JSON, ensure_ascii=False)
           + "\n```\n以上仅供参考。")
    out = parse_llm_json(raw)
    assert out.test_suggestion[0].startswith("补充 user=None")


def test_parse_json_embedded_in_prose():
    raw = "前缀散文 " + json.dumps(VALID_LLM_JSON, ensure_ascii=False) + " 后缀"
    out = parse_llm_json(raw)
    assert out.change_summary


def test_parse_missing_field_raises():
    bad = dict(VALID_LLM_JSON)
    del bad["riskReason"]
    with pytest.raises(LlmJsonParseError) as ei:
        parse_llm_json(json.dumps(bad, ensure_ascii=False))
    assert "riskReason" in str(ei.value)


def test_parse_invalid_json_raises():
    with pytest.raises(LlmJsonParseError):
        parse_llm_json("{not a json")


def test_parse_no_braces_raises():
    with pytest.raises(LlmJsonParseError):
        parse_llm_json("模型什么都没输出")


def test_parse_empty_raises():
    with pytest.raises(LlmJsonParseError):
        parse_llm_json("   ")


def test_parse_list_non_string_raises():
    bad = dict(VALID_LLM_JSON)
    bad["defectType"] = ["边界", 123]
    with pytest.raises(LlmJsonParseError):
        parse_llm_json(json.dumps(bad, ensure_ascii=False))


def test_parse_drops_blank_items_and_trims():
    payload = dict(VALID_LLM_JSON)
    payload["riskCode"] = ["  a.py: x ", "", "   "]
    out = parse_llm_json(json.dumps(payload, ensure_ascii=False))
    assert out.risk_code == ["a.py: x"]


def test_parse_root_must_be_object():
    with pytest.raises(LlmJsonParseError):
        parse_llm_json('["a", "b"]')


def test_strip_fence_without_fence_is_noop():
    assert strip_code_fence("  abc  ") == "abc"


# ---------------------------------------------------------------
# Diff 裁剪
# ---------------------------------------------------------------

def _commit_row():
    return {
        "id": 62, "project_id": 1, "commit_hash": "abc123",
        "commit_message": "fix: handle null user in order flow",
        "commit_time": None, "defect_label": 1,
    }


def _file(path, change_type, diff_text):
    from app.finetune.text_builder import FileDiffLike

    return FileDiffLike(path=path, change_type=change_type, diff_text=diff_text)


def _patch_sources(monkeypatch, files):
    from app.llm import commit_context as cc

    monkeypatch.setattr(cc, "fetch_single_commit", lambda conn, cid: _commit_row())
    monkeypatch.setattr(cc, "_resolve_files", lambda conn, row: (files, "git"))


def test_diff_skeleton_keeps_changes_drops_context(monkeypatch):
    diff = (
        "diff --git a/a.py b/a.py\n"
        "index 111..222 100644\n"
        "--- a/a.py\n"
        "+++ b/a.py\n"
        "@@ -1,3 +1,3 @@\n"
        " context line unchanged\n"
        "-old = 1\n"
        "+new = 2\n"
    )
    _patch_sources(monkeypatch, [_file("a.py", "MODIFY", diff)])
    ctx = load_commit_context(
        object(), 62, max_diff_chars=5000, max_file_chars=2000
    )
    assert "context line unchanged" not in ctx.diff_text
    assert "-old = 1" in ctx.diff_text
    assert "+new = 2" in ctx.diff_text
    assert "@@ -1,3 +1,3 @@" in ctx.diff_text
    assert ctx.commit_message.startswith("fix:")
    assert ctx.diff_truncated is False
    assert ctx.included_files == 1


def test_diff_per_file_truncation(monkeypatch):
    big = "\n".join(f"+line{i}" for i in range(500))
    _patch_sources(monkeypatch, [_file("big.py", "MODIFY", big)])
    ctx = load_commit_context(
        object(), 62, max_diff_chars=100000, max_file_chars=300
    )
    assert ctx.diff_truncated is True
    assert "big.py" in ctx.truncated_files
    assert "已截断" in ctx.diff_text
    assert len(ctx.diff_text) <= 100000


def test_diff_total_budget_truncation_skips_files(monkeypatch):
    files = [
        _file(f"f{i}.py", "MODIFY", "\n".join(f"+row{j}" for j in range(60)))
        for i in range(10)
    ]
    _patch_sources(monkeypatch, files)
    ctx = load_commit_context(
        object(), 62, max_diff_chars=800, max_file_chars=400
    )
    assert ctx.diff_truncated is True
    assert ctx.skipped_files > 0
    assert "未展示" in ctx.diff_text
    # 裁剪后总长度不超过预算 + 跳过提示的有限余量
    assert len(ctx.diff_text) < 800 + 200
    assert ctx.included_files + ctx.skipped_files == 10


def test_diff_high_churn_file_first(monkeypatch):
    small = _file("small.py", "MODIFY", "+a\n")
    large = _file("large.py", "MODIFY", "\n".join(f"+x{i}" for i in range(100)))
    _patch_sources(monkeypatch, [small, large])
    ctx = load_commit_context(
        object(), 62, max_diff_chars=10000, max_file_chars=5000
    )
    assert ctx.diff_text.index("large.py") < ctx.diff_text.index("small.py")


def test_diff_empty_uses_placeholder(monkeypatch):
    from app.llm import commit_context as cc

    monkeypatch.setattr(cc, "fetch_single_commit", lambda conn, cid: _commit_row())
    monkeypatch.setattr(cc, "_resolve_files", lambda conn, row: ([], "none"))
    ctx = load_commit_context(
        object(), 62, max_diff_chars=1000, max_file_chars=500
    )
    assert "无可读取的文本 Diff" in ctx.diff_text
    assert ctx.included_files == 0


# ---------------------------------------------------------------
# SHAP 文本
# ---------------------------------------------------------------

def _prediction(shap_block=None, p=0.241907):
    return FusionOnlinePredictResponse(
        commit_id=62, model_id=36, model_code="FINAL_FUSION_XGBOOST",
        model_version="v1", model_name="Final Fusion-XGBoost",
        prediction_label=0, defect_probability=p,
        normal_probability=round(1 - p, 6), risk_level="LOW",
        inference_time_ms=10, embedding_cache_hit=True, shap=shap_block,
    )


def _shap_block(status="SUCCESS"):
    contribs = [
        FeatureContributionSchema(
            feature_name="rexp", feature_display_name="近期开发经验",
            feature_value=8.0, shap_value=0.1379, abs_shap_value=0.1379,
            rank=i + 1, contribution="RISK" if i == 0 else "SAFE",
        )
        for i in range(15)
    ]
    if status != "SUCCESS":
        return ShapBlockSchema(
            status="FAILED", top_n=0, error_code="SHAP_ERROR",
            error_message="exploder boom",
        )
    return ShapBlockSchema(
        status="SUCCESS", explainer_type="TreeExplainer", value_unit="LOG_ODDS",
        base_value=0.3575, prediction_value=-1.1423, defect_probability=0.241907,
        top_n=15, jit_contributions=contribs,
        semantic_total_contribution=-1.6436, semantic_abs_contribution=1.6436,
        semantic_feature=contribs[0].model_copy(),
    )


def test_shap_context_readable_and_no_embedding_dims():
    text = format_shap_context(_prediction(_shap_block()), top_n=10)
    assert "riskLevel = LOW" in text
    assert "近期开发经验（rexp）= 8" in text
    assert "0.1379" in text
    assert "semanticTotalContribution = -1.6436" in text
    assert "embedding_" not in text
    assert "768 维已聚合" in text


def test_shap_context_failed_degrades_safely():
    text = format_shap_context(_prediction(_shap_block("FAILED")), top_n=10)
    assert "SHAP 本次不可用" in text
    assert "不得编造" in text


# ---------------------------------------------------------------
# LLMClient（httpx MockTransport，无真实网络）
# ---------------------------------------------------------------

def _client_with(handler):
    c = OpenAICompatibleClient(
        provider="deepseek", model="deepseek-chat",
        base_url="https://fake.example", api_key="sk-test", timeout=5.0,
    )
    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    return c


def _chat():
    return [ChatMessage(role="system", content="s"), ChatMessage(role="user", content="u")]


def test_client_success():
    def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "deepseek-chat"
        assert body["response_format"] == {"type": "json_object"}
        assert request.headers["Authorization"] == "Bearer sk-test"
        return httpx.Response(200, json={
            "model": "deepseek-chat",
            "choices": [{"message": {"content": '{"ok":1}'}}],
        })

    c = _client_with(handler)
    out = c.generate(_chat())
    assert isinstance(out, LlmRawResponse)
    assert out.content == '{"ok":1}'
    assert out.elapsed_ms >= 0


def test_client_timeout_maps_error():
    def handler(request):
        raise httpx.ConnectTimeout("timeout", request=request)

    c = _client_with(handler)
    with pytest.raises(LlmTimeoutError):
        c.generate(_chat())


def test_client_connection_error_maps_unavailable():
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    c = _client_with(handler)
    from app.llm.errors import LlmUnavailableError

    with pytest.raises(LlmUnavailableError):
        c.generate(_chat())


def test_client_http_500_maps_error():
    c = _client_with(lambda r: httpx.Response(500, text="internal boom"))
    with pytest.raises(LlmHttpError) as ei:
        c.generate(_chat())
    assert ei.value.status_code == 500


def test_client_bad_envelope_maps_error():
    c = _client_with(lambda r: httpx.Response(200, json={"unexpected": True}))
    with pytest.raises(LlmResponseError):
        c.generate(_chat())


def test_client_empty_content_maps_error():
    c = _client_with(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": "   "}}],
    }))
    with pytest.raises(LlmResponseError):
        c.generate(_chat())


def test_client_requires_api_key():
    with pytest.raises(LlmConfigError):
        OpenAICompatibleClient(
            provider="deepseek", model="deepseek-chat",
            base_url="https://fake.example", api_key="  ", timeout=5.0,
        )


# ---------------------------------------------------------------
# 编排 execute_llm_explanation
# ---------------------------------------------------------------

class _FakeLLM:
    def __init__(self, content=None, error=None):
        self.provider = "deepseek"
        self.model = "deepseek-chat"
        self._content = content
        self._error = error
        self.captured_messages = None

    def generate(self, messages, *, temperature=None, max_tokens=None):
        self.captured_messages = messages
        if self._error is not None:
            raise self._error
        return LlmRawResponse(
            content=self._content, provider=self.provider, model=self.model,
            elapsed_ms=42, raw={},
        )


def _patch_context(monkeypatch):
    from app.llm import orchestrator as orch
    from app.llm.commit_context import CommitContext

    ctx = CommitContext(
        commit_id=62, commit_hash="abc123",
        commit_message="fix: handle null user",
        diff_text="### File: a.py (MODIFY)\n+new = 2",
        diff_source="git", file_count=1, included_files=1,
        skipped_files=0, truncated_files=[], original_diff_chars=20,
        diff_truncated=False,
    )
    monkeypatch.setattr(orch, "load_commit_context",
                        lambda conn, cid, **kw: ctx)
    return ctx


def test_orchestrator_success(monkeypatch):
    from app.llm import orchestrator as orch

    _patch_context(monkeypatch)
    fake_llm = _FakeLLM(json.dumps(VALID_LLM_JSON, ensure_ascii=False))
    resp = execute_llm_explanation(
        62, top_n=10, conn=object(), llm_client=fake_llm,
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
    )
    assert resp.commit_id == 62 and resp.model_id == 36
    assert resp.risk_level == "LOW"
    assert resp.prediction_label == 0
    assert resp.change_summary.startswith("本次变更")
    assert resp.defect_type == ["边界条件", "空指针"]
    assert resp.llm_provider == "deepseek"
    assert resp.llm_model == "deepseek-chat"
    assert resp.inference_time_ms >= 0
    assert resp.shap_available is True
    assert resp.diff_source == "git"
    # Prompt 必须包含真实 Diff / SHAP / Commit Message，且不得出现 embedding_
    user_msg = fake_llm.captured_messages[-1].content
    assert "fix: handle null user" in user_msg
    assert "+new = 2" in user_msg
    assert "semanticTotalContribution" in user_msg
    assert "embedding_" not in user_msg
    sys_msg = fake_llm.captured_messages[0].content
    assert "不要" in sys_msg or "严禁" in sys_msg


def test_orchestrator_cache_hit_skips_llm(monkeypatch):
    _patch_context(monkeypatch)
    fake_llm = _FakeLLM(json.dumps(VALID_LLM_JSON, ensure_ascii=False))
    first = execute_llm_explanation(
        62, top_n=10, conn=object(), llm_client=fake_llm,
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
    )
    assert first.cached is False

    # 第二次：若再调 LLM 会抛错；命中缓存直接返回且带 cached 标记
    bomb = _FakeLLM(error=AssertionError("cache hit must not call LLM"))
    second = execute_llm_explanation(
        62, top_n=10, conn=object(), llm_client=bomb,
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
    )
    assert second.cached is True
    assert second.cached_at
    assert second.change_summary == first.change_summary

    # refresh=True 强制重新调用 LLM 并覆盖缓存
    again = execute_llm_explanation(
        62, top_n=10, conn=object(), llm_client=fake_llm,
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
        force_refresh=True,
    )
    assert again.cached is False


def test_orchestrator_prediction_error_propagates(monkeypatch):
    _patch_context(monkeypatch)

    def _raise(cid, top_n, conn=None):
        raise FusionInferenceError("无此 commit", error_code="COMMIT_NOT_FOUND")

    with pytest.raises(FusionInferenceError) as ei:
        execute_llm_explanation(
            999, conn=object(), llm_client=_FakeLLM("{}"),
            prediction_func=_raise,
        )
    assert ei.value.error_code == "COMMIT_NOT_FOUND"


def test_orchestrator_shap_failed_still_explains(monkeypatch):
    _patch_context(monkeypatch)
    fake_llm = _FakeLLM(json.dumps(VALID_LLM_JSON, ensure_ascii=False))
    resp = execute_llm_explanation(
        62, conn=object(), llm_client=fake_llm,
        prediction_func=lambda cid, top_n, conn=None:
            _prediction(_shap_block("FAILED")),
    )
    assert resp.shap_available is False
    assert resp.change_summary
    assert "不得编造" in fake_llm.captured_messages[-1].content


def test_orchestrator_llm_timeout_propagates(monkeypatch):
    _patch_context(monkeypatch)
    with pytest.raises(LlmTimeoutError):
        execute_llm_explanation(
            62, conn=object(),
            llm_client=_FakeLLM(error=LlmTimeoutError("slow")),
            prediction_func=lambda cid, top_n, conn=None: _prediction(None),
        )


def test_orchestrator_json_parse_failure_propagates(monkeypatch):
    _patch_context(monkeypatch)
    with pytest.raises(LlmJsonParseError):
        execute_llm_explanation(
            62, conn=object(),
            llm_client=_FakeLLM("我不想输出JSON"),
            prediction_func=lambda cid, top_n, conn=None: _prediction(None),
        )


def test_orchestrator_truncation_flags_in_prompt(monkeypatch):
    from app.llm import orchestrator as orch
    from app.llm.commit_context import CommitContext

    ctx = CommitContext(
        commit_id=62, commit_hash="h", commit_message="m",
        diff_text="d", diff_source="db", file_count=5, included_files=2,
        skipped_files=3, truncated_files=["big.py"], original_diff_chars=99999,
        diff_truncated=True,
    )
    monkeypatch.setattr(orch, "load_commit_context",
                        lambda conn, cid, **kw: ctx)
    fake_llm = _FakeLLM(json.dumps(VALID_LLM_JSON, ensure_ascii=False))
    resp = execute_llm_explanation(
        62, conn=object(), llm_client=fake_llm,
        prediction_func=lambda cid, top_n, conn=None: _prediction(None),
    )
    assert resp.diff_truncated is True
    assert "已按长度预算裁剪" in fake_llm.captured_messages[-1].content


def test_orchestrator_invalid_top_n():
    with pytest.raises(FusionInferenceError) as ei:
        execute_llm_explanation(1, top_n=0, conn=object())
    assert ei.value.error_code == "INVALID_ARGUMENT"


# ---------------------------------------------------------------
# 离线兜底解释（rule-based fallback）
# ---------------------------------------------------------------

def _six_segments_non_empty(resp) -> bool:
    return all([
        resp.change_summary, resp.risk_reason,
        resp.defect_type, resp.risk_code,
        resp.modify_suggestion, resp.test_suggestion,
    ])


def test_orchestrator_fallback_on_llm_timeout(monkeypatch):
    _patch_context(monkeypatch)
    resp = execute_llm_explanation(
        62, top_n=10, conn=object(),
        llm_client=_FakeLLM(error=LlmTimeoutError("slow")),
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
        allow_fallback=True,
    )
    assert resp.llm_provider == "local-fallback"
    assert resp.llm_model == "rule-based-v1"
    assert _six_segments_non_empty(resp)
    assert resp.inference_time_ms >= 0
    assert resp.shap_available is True
    # 兜底正文必须来自本地信息（SHAP top 特征展示名 / 变更文件）
    assert "SHAP" in resp.risk_reason
    assert any("a.py" in c for c in resp.risk_code)
    assert resp.raw_response  # 兜底原始文本也应回填


def test_orchestrator_fallback_disabled_still_raises(monkeypatch):
    """allow_fallback 默认 False：不改变既有调用方（含单测）行为。"""
    _patch_context(monkeypatch)
    with pytest.raises(LlmTimeoutError):
        execute_llm_explanation(
            62, conn=object(),
            llm_client=_FakeLLM(error=LlmTimeoutError("slow")),
            prediction_func=lambda cid, top_n, conn=None: _prediction(None),
        )


def test_orchestrator_fallback_works_without_shap(monkeypatch):
    _patch_context(monkeypatch)
    resp = execute_llm_explanation(
        62, conn=object(),
        llm_client=_FakeLLM(error=LlmTimeoutError("slow")),
        prediction_func=lambda cid, top_n, conn=None:
            _prediction(_shap_block("FAILED")),
        allow_fallback=True,
    )
    assert resp.llm_provider == "local-fallback"
    assert resp.shap_available is False
    assert _six_segments_non_empty(resp)
    assert "SHAP" in resp.risk_reason  # 明确说明 SHAP 不可用


def test_orchestrator_fallback_result_is_cached(monkeypatch):
    _patch_context(monkeypatch)
    first = execute_llm_explanation(
        62, conn=object(),
        llm_client=_FakeLLM(error=LlmTimeoutError("slow")),
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
        allow_fallback=True,
    )
    assert first.cached is False
    # 第二次命中兜底缓存，不再调用（若调用会抛错）
    bomb = _FakeLLM(error=AssertionError("cache hit must not call LLM"))
    second = execute_llm_explanation(
        62, conn=object(), llm_client=bomb,
        prediction_func=lambda cid, top_n, conn=None: _prediction(_shap_block()),
        allow_fallback=True,
    )
    assert second.cached is True
    assert second.llm_provider == "local-fallback"
    assert second.change_summary == first.change_summary


def test_build_fallback_segments_is_pure_and_complete(monkeypatch):
    from app.llm.commit_context import CommitContext

    ctx = CommitContext(
        commit_id=62, commit_hash="abc", commit_message="fix: null user",
        diff_text=("### File: a.py (MODIFY)\n+new = 2\n-old = 1\n"
                   "### File: b.py (ADD)\n+add = 3"),
        diff_source="git", file_count=2, included_files=2,
        skipped_files=0, truncated_files=[], original_diff_chars=30,
        diff_truncated=False,
    )
    seg = build_fallback_segments(_prediction(_shap_block()), ctx, None)
    assert seg.change_summary.startswith("提交说明")
    assert "a.py" in seg.change_summary
    assert seg.risk_reason
    assert seg.defect_type
    assert any("a.py" in c for c in seg.risk_code)
    assert seg.modify_suggestion and seg.test_suggestion
    # to_dict 字段名必须与 parse_llm_json 口径一致
    assert set(seg.to_dict()) == {
        "changeSummary", "riskReason", "defectType",
        "riskCode", "modifySuggestion", "testSuggestion",
    }


# ---------------------------------------------------------------
# HTTP 协议
# ---------------------------------------------------------------

http_client = TestClient(app)


def _ok_llm_response():
    from app.schemas.llm_explain_schema import LlmExplainResponse

    return LlmExplainResponse(
        commit_id=62, model_id=36, model_code="FINAL_FUSION_XGBOOST",
        model_version="v1", model_name="Final Fusion-XGBoost",
        prediction_label=0, defect_probability=0.241907,
        normal_probability=0.758093, risk_level="LOW",
        change_summary="s", risk_reason="r",
        defect_type=["a"], risk_code=["a.py: 1"],
        modify_suggestion=["m"], test_suggestion=["t"],
        llm_provider="deepseek", llm_model="deepseek-chat",
        inference_time_ms=5, raw_response="{}",
        shap_available=True, diff_source="git", diff_truncated=False,
        original_diff_chars=20, included_files=1, file_count=1, top_n=10,
    )


def test_http_explain_success(monkeypatch):
    from app.api import llm_explain_api as lapi

    monkeypatch.setattr(
        lapi, "execute_llm_explanation",
        lambda cid, top_n=10, **kwargs: _ok_llm_response(),
    )
    r = http_client.post("/api/engine/explain/62")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == 200
    d = body["data"]
    assert d["commitId"] == 62
    assert d["llmProvider"] == "deepseek"
    assert d["riskLevel"] == "LOW"
    assert d["defectType"] == ["a"]
    assert d["changeSummary"] == "s"
    assert body.get("errorCode") is None


def test_http_explain_llm_timeout_envelope(monkeypatch):
    from app.api import llm_explain_api as lapi

    def _raise(cid, top_n=10, **kwargs):
        raise LlmTimeoutError(">60s")

    monkeypatch.setattr(lapi, "execute_llm_explanation", _raise)
    r = http_client.post("/api/engine/explain/62")
    body = r.json()
    assert r.status_code == 200
    assert body["code"] == 500
    assert body["errorCode"] == "LLM_TIMEOUT"
    assert body["data"] is None


def test_http_explain_llm_http500_envelope(monkeypatch):
    from app.api import llm_explain_api as lapi

    def _raise(cid, top_n=10, **kwargs):
        raise LlmHttpError("HTTP 500 x", status_code=500)

    monkeypatch.setattr(lapi, "execute_llm_explanation", _raise)
    body = http_client.post("/api/engine/explain/62").json()
    assert body["code"] == 500
    assert body["errorCode"] == "LLM_HTTP_ERROR"


def test_http_explain_json_parse_envelope(monkeypatch):
    from app.api import llm_explain_api as lapi

    def _raise(cid, top_n=10, **kwargs):
        raise LlmJsonParseError("缺字段 riskReason")

    monkeypatch.setattr(lapi, "execute_llm_explanation", _raise)
    body = http_client.post("/api/engine/explain/62").json()
    assert body["code"] == 500
    assert body["errorCode"] == "LLM_JSON_PARSE_ERROR"


def test_http_explain_commit_missing_envelope(monkeypatch):
    from app.api import llm_explain_api as lapi

    def _raise(cid, top_n=10, **kwargs):
        raise FusionInferenceError("no commit", error_code="COMMIT_NOT_FOUND")

    monkeypatch.setattr(lapi, "execute_llm_explanation", _raise)
    body = http_client.post("/api/engine/explain/999999").json()
    assert body["errorCode"] == "COMMIT_NOT_FOUND"


def test_http_explain_topn_validation():
    assert http_client.post("/api/engine/explain/62?top_n=0").status_code == 422
    assert http_client.post("/api/engine/explain/62?top_n=16").status_code == 422
