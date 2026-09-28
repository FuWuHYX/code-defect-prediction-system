"""样本去重：fingerprint + duplicate_group。

fingerprint = SHA256( normalize(commit_message) + "\n" + normalize(diff_text) )
    normalize：去除首尾空白 + 连续空白折叠为单个空格（格式化差异不影响指纹）。

duplicate 判定（二者任一命中即视为重复，保留最早一条为组内主样本）：
    1. 完整 commit_hash 相同（fork / cherry-pick 场景）
    2. fingerprint 相同（同 message + 同 diff）
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Dict, List

_WS_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """空白归一化：strip + 连续空白折叠为单空格。"""
    return _WS_RE.sub(" ", (text or "").strip())


def compute_fingerprint(commit_message: str, diff_text: str) -> str:
    """SHA256(normalized_message + '\n' + normalized_diff)，32 字节十六进制。"""
    normalized = (
        normalize_text(commit_message) + "\n" + normalize_text(diff_text)
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass
class DedupResult:
    fingerprint_by_id: Dict[int, str]
    group_by_id: Dict[int, str]        # commit_id -> group id（空串=无重复）
    reason_by_id: Dict[int, str]       # SAME_HASH / SAME_FINGERPRINT
    duplicate_ids: List[int]           # 被排除出 split 的 commit_id（组内非主样本）
    group_count: int

    @property
    def unique_count(self) -> int:
        return len(self.fingerprint_by_id) - len(self.duplicate_ids)


def assign_duplicate_groups(samples: List) -> DedupResult:
    """为样本分配去重组；主样本 = 组内 commit_time 最早（并列取 commit_id 小）。

    samples 元素需要属性：commit_id / commit_hash / text / commit_time。
    text 为 [COMMIT][FILE][DIFF] 构建文本（message+diff），直接归一化取指纹；
    若样本自带 commit_message/diff_text 字段则优先使用。
    """
    fingerprint_by_id: Dict[int, str] = {}
    for s in samples:
        message = getattr(s, "commit_message", None)
        diff = getattr(s, "diff_text", None)
        if message is not None and diff is not None:
            fp = compute_fingerprint(message, diff)
        else:
            fp = compute_fingerprint(s.text, "")
        fingerprint_by_id[int(s.commit_id)] = fp

    def _sort_key(s):
        return (str(s.commit_time or ""), int(s.commit_id))

    # 组键 -> 组内样本列表；hash 组优先（最强证据）
    hash_groups: Dict[str, List] = {}
    fp_groups: Dict[str, List] = {}
    for s in samples:
        hash_groups.setdefault(s.commit_hash, []).append(s)
        fp_groups.setdefault(fingerprint_by_id[int(s.commit_id)], []).append(s)

    union = {}

    def _add_group(key: str, members: List):
        if key in union:
            union[key] = list({id(x): x for x in union[key] + members}.values())
        else:
            union[key] = list(members)

    for h, members in hash_groups.items():
        if len(members) > 1:
            _add_group("H:" + h, members)
    for fp, members in fp_groups.items():
        if len(members) > 1:
            _add_group("F:" + fp, members)

    group_by_id: Dict[int, str] = {}
    reason_by_id: Dict[int, str] = {}
    duplicate_ids: List[int] = []
    group_count = 0
    for key, members in union.items():
        if len(members) < 2:
            continue
        group_count += 1
        group_id = f"dup_{group_count:04d}"
        reason = "SAME_HASH" if key.startswith("H:") else "SAME_FINGERPRINT"
        ordered = sorted(members, key=_sort_key)
        for s in ordered:
            cid = int(s.commit_id)
            group_by_id[cid] = group_id
            reason_by_id[cid] = reason
        duplicate_ids.extend(int(s.commit_id) for s in ordered[1:])

    return DedupResult(
        fingerprint_by_id=fingerprint_by_id,
        group_by_id=group_by_id,
        reason_by_id=reason_by_id,
        duplicate_ids=sorted(duplicate_ids),
        group_count=group_count,
    )
