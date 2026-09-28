"""SZZ 候选置信度（简单、可解释、无模型）。

单条 evidence：
    HIGH  明确 bug-fix + 删除有效代码行 + 时间关系正常 +
          普通历史 commit（非 root、非 merge）
    LOW   命中任一降权因素：root commit / merge commit /
          注释行 / 大块删除 / 生成类文件
聚合到 inducing commit：
    HIGH  至少一条 HIGH evidence，且存在多信号
          （evidence>=2 行 或 跨>=2 文件 或 被>=2 个 fix 指向）
    MEDIUM 仅单条 HIGH evidence（单信号，存在不确定性）
    LOW   全部 evidence 均为 LOW
"""

from app.szz.szz_config import CONFIDENCE_RANK
from app.szz.line_rules import LINE_COMMENT


def evidence_level(*, line_type: str, is_root: bool, is_merge: bool,
                   large_delete: bool) -> str:
    if is_root or is_merge:
        return "LOW"
    if line_type == LINE_COMMENT:
        return "LOW"
    if large_delete:
        return "LOW"
    return "HIGH"


def aggregate_level(levels, evidence_count: int, affected_files: int,
                    fix_commit_count: int) -> str:
    """levels: 该 inducing commit 全部 evidence 的置信度集合。"""
    has_high = any(CONFIDENCE_RANK[x] >= CONFIDENCE_RANK["HIGH"] for x in levels)
    if not has_high:
        return "LOW"
    multi_signal = (
        evidence_count >= 2 or affected_files >= 2 or fix_commit_count >= 2
    )
    return "HIGH" if multi_signal else "MEDIUM"


def meets_min_level(level: str, min_level: str) -> bool:
    return CONFIDENCE_RANK[level] >= CONFIDENCE_RANK[min_level]
