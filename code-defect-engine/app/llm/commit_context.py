"""LLM 输入上下文：Commit Message + 裁剪后的 Diff。

裁剪策略（在有限字符预算内保留最有审查价值的信息）：
    1. Commit Message 完整保留，不参与裁剪；
    2. 文件按改动量（churn：diff_text 长度）从大到小排序——
       大改动文件通常风险更高，优先保留；
    3. 单文件块只保留差异骨架与增删行：
       diff/index/---/+++/@@ 头 + 以 '+'/'-' 开头的增删行，
       丢弃未修改的上下文行（@@ 行仍作为定位锚点）；
    4. 单文件超过 LLM_MAX_FILE_CHARS 截断并标注；
    5. 总量超过 LLM_MAX_DIFF_CHARS 停止追加后续文件并标注跳过数量。

绝不对无限长 Diff 照单全收；二进制/空 diff 文件计入文件数但不占预算。
"""

from dataclasses import dataclass, field
from typing import List, Optional

from app.core.logger import get_logger
from app.finetune.data_source import (
    DiffParseError,
    FileDiffLike,
    _resolve_files,
    fetch_single_commit,
)

logger = get_logger(__name__)

FILE_TRUNCATED_MARK = "\n...[该文件差异过长，已截断]..."

# 保留的差异头前缀（定位/元信息）与增删行
_KEEP_PREFIXES = ("diff --git", "index ", "--- ", "+++ ", "@@", "+", "-")


@dataclass
class CommitContext:
    commit_id: int
    commit_hash: str
    commit_message: str
    diff_text: str                       # 裁剪后拼接好的文本
    diff_source: str                     # db / git / none
    file_count: int = 0                  # 原始文件数（含二进制）
    included_files: int = 0              # 实际纳入文本的文件数
    skipped_files: int = 0               # 因总预算被整体跳过的文件数
    truncated_files: List[str] = field(default_factory=list)
    original_diff_chars: int = 0         # 裁剪前总字符（增删行骨架口径）
    diff_truncated: bool = False


def _skeleton_lines(diff_text: str) -> List[str]:
    """抽取差异骨架：文件/hunk 头 + 增删行，丢弃未修改上下文行。"""
    kept: List[str] = []
    for line in diff_text.splitlines():
        if line.startswith(_KEEP_PREFIXES):
            kept.append(line)
    return kept


def _build_file_block(path: str, change_type: str, lines: List[str],
                      max_file_chars: int) -> tuple[str, bool]:
    header = f"### File: {path} ({change_type})"
    body = "\n".join(lines)
    truncated = False
    budget = max(200, max_file_chars - len(header))
    if len(body) > budget:
        body = body[:budget]
        truncated = True
    block = header + "\n" + body + (FILE_TRUNCATED_MARK if truncated else "")
    return block, truncated


def load_commit_context(
    conn,
    commit_id: int,
    *,
    max_diff_chars: int,
    max_file_chars: int,
) -> CommitContext:
    """读取 commit 元信息并构造裁剪后的 Diff 文本（复用 DB→Git 兜底）。"""
    row = fetch_single_commit(conn, commit_id)

    files: List[FileDiffLike] = []
    source = "none"
    try:
        files, source = _resolve_files(conn, row)
    except DiffParseError as e:
        # 无 Diff 不应让 LLM 流程崩溃：给出明确空上下文，由模型据此说明信息不足
        logger.warning("LLM 上下文无法获取 Diff commit_id=%s: %s", commit_id, e)
        files, source = [], "none"

    # 改动量大的文件优先（高风险文件优先保留）
    textual = [f for f in files if (f.diff_text or "").strip()]
    textual.sort(key=lambda f: len(f.diff_text or ""), reverse=True)

    blocks: List[str] = []
    included = 0
    skipped = 0
    truncated_files: List[str] = []
    original_chars = 0
    used = 0

    for f in textual:
        lines = _skeleton_lines(f.diff_text)
        original_chars += sum(len(x) + 1 for x in lines)
        block, was_truncated = _build_file_block(
            f.path, f.change_type, lines, max_file_chars
        )
        if was_truncated:
            truncated_files.append(f.path)

        if used + len(block) > max_diff_chars and blocks:
            # 预算耗尽：剩余文件整体跳过（第一个文件无论如何保留）
            skipped += 1
            continue
        blocks.append(block)
        used += len(block) + 2
        included += 1

    diff_truncated = bool(truncated_files) or skipped > 0
    if blocks:
        diff_text = "\n\n".join(blocks)
        if used > max_diff_chars:
            diff_text = diff_text[:max_diff_chars]
        if skipped:
            diff_text += f"\n\n...[另有 {skipped} 个文件因长度限制未展示]..."
    else:
        diff_text = "（本次变更无可读取的文本 Diff，可能是纯二进制文件或 Diff 缺失）"

    return CommitContext(
        commit_id=int(row["id"]),
        commit_hash=row.get("commit_hash") or "",
        commit_message=row.get("commit_message") or "",
        diff_text=diff_text,
        diff_source=source,
        file_count=len(files),
        included_files=included,
        skipped_files=skipped,
        truncated_files=truncated_files,
        original_diff_chars=original_chars,
        diff_truncated=diff_truncated,
    )
