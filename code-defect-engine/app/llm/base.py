"""LLM 客户端统一抽象。

业务只依赖 LLMClient.generate(messages)，不绑死任何厂商；
当前唯一实现为 OpenAI 兼容协议（OpenAICompatibleClient），
后续可新增 Azure / 国产私有部署等实现，而编排层无需改动。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ChatMessage:
    role: str            # system / user
    content: str


@dataclass
class LlmRawResponse:
    """一次成功的 LLM 原始返回（content 为模型生成文本，待 JSON 解析）。"""

    content: str
    provider: str
    model: str
    elapsed_ms: int
    raw: dict = field(default_factory=dict)


class LLMClient(ABC):
    """统一 LLM 客户端接口。

    实现方负责：鉴权、HTTP 调用、超时、协议错误转换；
    所有失败必须抛出 app.llm.errors.LlmError 子类，不返回半成品。
    """

    provider: str = "base"
    model: str = "base"

    @abstractmethod
    def generate(
        self,
        messages: List[ChatMessage],
        *,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> LlmRawResponse:
        """生成一次补全；要求模型输出 JSON 文本（由上层解析）。"""
        raise NotImplementedError
