"""OpenAI 兼容 Chat Completions 客户端（DeepSeek / Qwen / Moonshot / OpenAI）。

协议：POST {base_url}/chat/completions
      Authorization: Bearer {api_key}
所有厂商差异收敛在 .env 配置（base_url / model / key），代码不写死任一厂商。
"""

import time
from typing import List, Optional

import httpx

from app.core.logger import get_logger
from app.llm.base import ChatMessage, LLMClient, LlmRawResponse
from app.llm.errors import (
    LlmConfigError,
    LlmHttpError,
    LlmResponseError,
    LlmTimeoutError,
    LlmUnavailableError,
)

logger = get_logger(__name__)


class OpenAICompatibleClient(LLMClient):
    """走 /chat/completions 的统一客户端。"""

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        base_url: str,
        api_key: str,
        timeout: float = 60.0,
    ):
        if not base_url or not base_url.strip():
            raise LlmConfigError("缺少 LLM_BASE_URL 配置")
        if not api_key or not api_key.strip():
            # 不落明文 key，仅提示配置项名
            raise LlmConfigError("缺少 LLM_API_KEY 配置，请在 code-defect-engine/.env 中填写")
        self.provider = provider or "openai-compatible"
        self.model = model
        self._endpoint = base_url.rstrip("/") + "/chat/completions"
        self._timeout = float(timeout)
        self._client = httpx.Client(timeout=self._timeout)
        self._headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
        }

    def generate(
        self,
        messages: List[ChatMessage],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> LlmRawResponse:
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": 0.2 if temperature is None else float(temperature),
            "max_tokens": 1200 if max_tokens is None else int(max_tokens),
            # 主流 OpenAI 兼容厂商均支持 JSON 模式，显著降低解析失败率
            "response_format": {"type": "json_object"},
        }

        logger.info(
            "LLM request provider=%s model=%s endpoint=%s messages=%d",
            self.provider, self.model, self._endpoint, len(messages),
        )
        t0 = time.perf_counter()
        try:
            resp = self._client.post(
                self._endpoint, headers=self._headers, json=payload
            )
        except httpx.TimeoutException as e:
            raise LlmTimeoutError(
                f"LLM 请求超时（>{self._timeout}s）：{type(e).__name__}"
            ) from e
        except httpx.TransportError as e:
            raise LlmUnavailableError(
                f"LLM 网关不可达：{type(e).__name__}: {e}"
            ) from e

        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
        if resp.status_code != 200:
            # 不回显完整响应体（可能含敏感信息），截断保留排错线索
            snippet = (resp.text or "")[:500].replace("\n", " ")
            raise LlmHttpError(
                f"LLM 服务返回 HTTP {resp.status_code}：{snippet}",
                status_code=resp.status_code,
            )

        try:
            body = resp.json()
        except ValueError as e:
            raise LlmResponseError("LLM 响应不是合法 JSON 信封") from e

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LlmResponseError(
                f"LLM 响应缺少 choices[0].message.content：{str(body)[:300]}"
            ) from e
        if not isinstance(content, str) or not content.strip():
            raise LlmResponseError("LLM 返回内容为空")

        logger.info(
            "LLM response ok provider=%s model=%s elapsed_ms=%d chars=%d",
            self.provider, self.model, elapsed_ms, len(content),
        )
        return LlmRawResponse(
            content=content,
            provider=self.provider,
            model=body.get("model") or self.model,
            elapsed_ms=elapsed_ms,
            raw=body,
        )

    def close(self):
        self._client.close()
