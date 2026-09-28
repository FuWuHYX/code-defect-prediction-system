"""LLMClient 工厂：按 .env 配置构造当前 provider 客户端。

当前仅有 OpenAI 兼容实现一个具体 provider，新增厂商时在此分发，
编排层始终只依赖 LLMClient 抽象。
"""

from app.core.config import settings
from app.llm.base import LLMClient
from app.llm.openai_compatible_client import OpenAICompatibleClient


def build_llm_client() -> LLMClient:
    """根据当前配置构造 LLM 客户端；缺 key/base_url 抛 LLM_NOT_CONFIGURED。"""
    return OpenAICompatibleClient(
        provider=settings.LLM_PROVIDER,
        model=settings.LLM_MODEL,
        base_url=settings.LLM_BASE_URL,
        api_key=settings.LLM_API_KEY,
        timeout=settings.LLM_TIMEOUT,
    )
