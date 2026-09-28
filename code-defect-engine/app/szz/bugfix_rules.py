"""Bug-fixing Commit 识别：Message 规则（无 LLM、大小写不敏感、单词边界）。

判定优先级：
    1. 明确 bug-fix 关键词（\\b 边界 / 中文子串）命中 -> 候选；
       即使同时像 docs/refactor/merge 也保留（关键词可覆盖排除）；
    2. 否则命中文档/格式/重构/测试/CI/发布/合并排除规则 -> 非候选，记录原因；
    3. 其余普通提交 -> 非候选。

"prefix"/"fixture" 不会因为包含 fix 而误判：英文全部使用正则单词边界。
"""

import re
from dataclasses import dataclass
from typing import List, Optional

from app.szz.szz_config import (
    BUGFIX_KEYWORDS_EN,
    BUGFIX_KEYWORDS_ZH,
    CONVENTIONAL_PREFIX_RULES,
    EXCLUSION_RULES,
)

# 英文统一正则：bug fix / bugfix 长短语优先，全部带单词边界
_EN_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in BUGFIX_KEYWORDS_EN) + r")\b",
    flags=re.IGNORECASE,
)

# Conventional Commits：前缀形如 "docs:" / "test(parser):" / "refactor!:"
_PREFIX_PATTERN = re.compile(
    r"^\s*(" + "|".join(
        re.escape(p)
        for values in CONVENTIONAL_PREFIX_RULES.values()
        for p in values
    ) + r")(?:\([^)]*\))?!?\s*:",
    flags=re.IGNORECASE,
)
_COMPILED_EXCLUSIONS = {
    reason: re.compile(pattern, flags=re.IGNORECASE)
    for reason, pattern in EXCLUSION_RULES.items()
}


@dataclass
class BugfixDecision:
    is_candidate: bool
    matched_keywords: List[str]
    excluded_reason: Optional[str]
    is_merge: bool

    def as_dict(self) -> dict:
        return {
            "is_bugfix_candidate": self.is_candidate,
            "matched_keywords": self.matched_keywords,
            "excluded_reason": self.excluded_reason,
            "is_merge": self.is_merge,
        }


def find_bugfix_keywords(message: str) -> List[str]:
    """返回命中的 bug-fix 关键词（去重、保序、英文统一小写展示）。"""
    if not message:
        return []
    hit = []
    for m in _EN_PATTERN.finditer(message):
        kw = m.group(1).lower()
        if kw not in hit:
            hit.append(kw)
    for kw in BUGFIX_KEYWORDS_ZH:
        if kw in message and kw not in hit:
            hit.append(kw)
    return hit


def _find_exclusion(message: str, is_merge: bool) -> Optional[str]:
    """按排除规则找原因；Conventional 前缀优先于通用词匹配。"""
    m = _PREFIX_PATTERN.match(message or "")
    if m:
        token = m.group(1).lower()
        for reason, tokens in CONVENTIONAL_PREFIX_RULES.items():
            if token in tokens:
                return reason
    if is_merge:
        return "MERGE_COMMIT"
    for reason, pattern in _COMPILED_EXCLUSIONS.items():
        if pattern.search(message or ""):
            return reason
    return None


def classify_message(
    message: str, is_merge: bool = False
) -> BugfixDecision:
    """分类一条 Commit Message。

    is_merge 由 git 双亲元数据给出（权威）；无法访问 git 时调用方可传 False，
    MERGE_COMMIT 仍可由消息规则兜底识别。
    """
    keywords = find_bugfix_keywords(message)
    if keywords:
        # 明确 bug-fix 关键词覆盖一切排除（任务规则）
        return BugfixDecision(
            is_candidate=True, matched_keywords=keywords,
            excluded_reason=None, is_merge=bool(is_merge),
        )
    reason = _find_exclusion(message, is_merge)
    return BugfixDecision(
        is_candidate=False, matched_keywords=[],
        excluded_reason=reason, is_merge=bool(is_merge),
    )
