"""LLM 输出 JSON 的健壮解析。

处理真实模型常见的不合规输出：
    - ```json ... ``` markdown 代码围栏；
    - JSON 前后的解释性散文；
    - 字段缺失 / 字段类型错误；
    - 非法 JSON。
解析失败一律抛 LlmJsonParseError（携带可枚举错误码），不返回半成品。
"""

import json
from dataclasses import dataclass
from typing import List, Tuple

from app.llm.errors import LlmJsonParseError

STRING_FIELDS = ("changeSummary", "riskReason")
LIST_FIELDS = ("defectType", "riskCode", "modifySuggestion", "testSuggestion")
REQUIRED_FIELDS = STRING_FIELDS + LIST_FIELDS

# 单条建议/代码片段的安全长度（防止模型失控输出超长文本）
MAX_ITEM_LEN = 1000
MAX_STRING_LEN = 3000


@dataclass
class LlmStructuredExplanation:
    change_summary: str
    risk_reason: str
    defect_type: List[str]
    risk_code: List[str]
    modify_suggestion: List[str]
    test_suggestion: List[str]

    def to_dict(self) -> dict:
        return {
            "changeSummary": self.change_summary,
            "riskReason": self.risk_reason,
            "defectType": self.defect_type,
            "riskCode": self.risk_code,
            "modifySuggestion": self.modify_suggestion,
            "testSuggestion": self.test_suggestion,
        }


def strip_code_fence(text: str) -> str:
    """去除 ```json ... ``` / ``` ... ``` 围栏（若无围栏原样返回）。"""
    s = text.strip()
    if s.startswith("```"):
        # 去掉首行（``` 或 ```json）
        first_nl = s.find("\n")
        if first_nl != -1:
            s = s[first_nl + 1 :]
        if s.rstrip().endswith("```"):
            s = s.rstrip()[: -3]
    return s.strip()


def _extract_json_span(text: str) -> Tuple[int, int]:
    """定位首个 '{' 与最后一个 '}'，容忍 JSON 外的解释文本。"""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise LlmJsonParseError("LLM 输出中未找到 JSON 对象（缺少花括号）")
    return start, end


def _coerce_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise LlmJsonParseError(f"字段 {field} 必须是字符串数组")
    items: List[str] = []
    for v in value:
        if not isinstance(v, str):
            raise LlmJsonParseError(f"字段 {field} 存在非字符串元素")
        v = v.strip()
        if v:
            items.append(v[:MAX_ITEM_LEN])
    return items


def parse_llm_json(content: str) -> LlmStructuredExplanation:
    """把 LLM 文本解析为结构化解释；任何不合规均抛 LlmJsonParseError。"""
    if not content or not content.strip():
        raise LlmJsonParseError("LLM 输出为空")

    cleaned = strip_code_fence(content)
    start, end = _extract_json_span(cleaned)
    fragment = cleaned[start : end + 1]

    try:
        obj = json.loads(fragment)
    except json.JSONDecodeError as e:
        raise LlmJsonParseError(f"LLM 输出不是合法 JSON：{e.msg}（位置 {e.pos}）") from e
    if not isinstance(obj, dict):
        raise LlmJsonParseError("LLM 输出的 JSON 根节点必须是对象")

    missing = [k for k in REQUIRED_FIELDS if k not in obj]
    if missing:
        raise LlmJsonParseError(f"LLM 输出缺少必填字段：{', '.join(missing)}")

    strings = {}
    for field in STRING_FIELDS:
        v = obj[field]
        if not isinstance(v, str) or not v.strip():
            raise LlmJsonParseError(f"字段 {field} 必须是非空字符串")
        strings[field] = v.strip()[:MAX_STRING_LEN]

    lists = {field: _coerce_str_list(obj[field], field) for field in LIST_FIELDS}

    return LlmStructuredExplanation(
        change_summary=strings["changeSummary"],
        risk_reason=strings["riskReason"],
        defect_type=lists["defectType"],
        risk_code=lists["riskCode"],
        modify_suggestion=lists["modifySuggestion"],
        test_suggestion=lists["testSuggestion"],
    )
