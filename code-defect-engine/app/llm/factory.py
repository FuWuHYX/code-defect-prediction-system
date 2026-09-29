"""LLMClient 工厂：按 .env 配置构造当前 provider 客户端。

当前仅有 OpenAI 兼容实现一个具体 provider，新增厂商时在此分发，
编排层始终只依赖 LLMClient 抽象。
"""

import threading
from typing import Optional

from app.core.config import settings
from app.llm.base import LLMClient
from app.llm.openai_compatible_client import OpenAICompatibleClient

# 进程级共享客户端：底层 httpx.Client 持有连接池，
# 随请求反复重建会累积半开连接并增加握手开销。
_shared_client: Optional[LLMClient] = None
_shared_client_lock = threading.Lock()


def build_llm_client() -> LLMClient:
    """返回进程级共享的 LLM 客户端（按 .env 配置惰性构造一次）。

    配置在进程生命周期内不变，单例复用即可；双重检查加锁避免
    并发首调时重复构造。缺 key/base_url 时抛 LLM_NOT_CONFIGURED。
    """
    global _shared_client
    if _shared_client is None:
        with _shared_client_lock:
            if _shared_client is None:
                _shared_client = OpenAICompatibleClient(
                    provider=settings.LLM_PROVIDER,
                    model=settings.LLM_MODEL,
                    base_url=settings.LLM_BASE_URL,
                    api_key=settings.LLM_API_KEY,
                    timeout=settings.LLM_TIMEOUT,
                )
    return _shared_client
