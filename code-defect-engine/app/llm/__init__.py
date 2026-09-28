"""大语言模型解释包。

职责：基于 Commit Message + Diff + Final Fusion 预测 + SHAP 可解释信息，
生成 changeSummary / riskReason / defectType / riskCode /
modifySuggestion / testSuggestion 六段辅助分析。

边界：LLM 只解释与建议，不参与最终分类，不写业务库。
"""

from app.llm.base import ChatMessage, LLMClient, LlmRawResponse
from app.llm.errors import (
    LlmConfigError,
    LlmError,
    LlmHttpError,
    LlmJsonParseError,
    LlmResponseError,
    LlmTimeoutError,
    LlmUnavailableError,
)

__all__ = [
    "ChatMessage",
    "LLMClient",
    "LlmRawResponse",
    "LlmError",
    "LlmConfigError",
    "LlmHttpError",
    "LlmJsonParseError",
    "LlmResponseError",
    "LlmTimeoutError",
    "LlmUnavailableError",
]
