"""微调样本文本构建器。

输入格式（严格遵循任务书，绝不包含 commit_hash）：

    [COMMIT]
    <commit message>
    [FILE]
    <path>
    [DIFF]
    <保留 + / - 改动行与上下文行的补丁内容>
    [FILE]
    <path>
    [DIFF]
    ...

规则：
    - 保留变更方向：'+' / '-' 行原样保留；同时保留空格开头的上下文行；
    - 剥离补丁元信息：diff --git / index / @@ / --- / +++ / new file mode /
      deleted file mode / similarity index / rename from|to 等；
    - 排除二进制、图片、jar/class、node_modules/target/dist 等产物；
    - commit message 为空时只使用 Diff；
    - 可解释截断：字符预算内【先装全部 +/- 改动行，再补上下文行】，
      文件按顺序排列、预算耗尽即止并置 truncated=True；
      tokenizer 另以 max_length=512 硬截断兜底（绝不简单 text[:512]）。
"""

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

from app.finetune.finetune_config import (
    BINARY_EXTENSIONS,
    EXCLUDED_PATH_PARTS,
    TEXT_MAX_CHARS,
)

# commit message 的字符预算（Diff 是主体，message 仅占少量预算）
MESSAGE_MAX_CHARS = 1500

# 补丁中需要丢弃的元信息行前缀
_META_PREFIXES = (
    "diff --git ",
    "index ",
    "new file mode ",
    "old mode ",
    "new mode ",
    "deleted file mode ",
    "similarity index ",
    "dissimilarity index ",
    "rename from ",
    "rename to ",
    "copy from ",
    "copy to ",
    "--- ",
    "+++ ",
    "@@ ",
)
_META_EXACT = ("\\ No newline at end of file",)


@dataclass
class FileDiffLike:
    """文本构建所需的最小文件结构（兼容 pydantic CommitFileDiff 与 dataclass）。"""

    path: str
    change_type: str = "MODIFY"
    diff_text: Optional[str] = None  # None 表示二进制 / 无文本补丁


@dataclass
class BuiltCommitText:
    text: str
    text_chars: int
    used_files: int = 0
    skipped_binary: int = 0
    skipped_path: int = 0
    truncated: bool = False
    changed_lines: int = 0
    context_lines: int = 0


def _normalize(text: Optional[str]) -> str:
    if not text:
        return ""
    return "\n".join(
        line.rstrip() for line in text.replace("\r\n", "\n").split("\n")
    ).strip()


def is_excluded_path(path: str) -> bool:
    """路径是否命中 node_modules / target / dist 等排除目录。"""
    parts = {p for p in path.replace("\\", "/").split("/") if p}
    return bool(parts & EXCLUDED_PATH_PARTS)


def is_binary_path(path: str) -> bool:
    lower = path.lower()
    return any(lower.endswith(ext) for ext in BINARY_EXTENSIONS)


def split_patch_lines(diff_text: str) -> Tuple[List[str], List[str]]:
    """把单文件补丁拆成 (改动行, 上下文行)，丢弃全部元信息行。"""
    changed: List[str] = []
    context: List[str] = []
    for raw in diff_text.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip("\r")
        if not line:
            continue
        if line in _META_EXACT:
            continue
        # +++ / --- 已在 _META_PREFIXES 中排除；这里先判元信息
        if any(line.startswith(prefix) for prefix in _META_PREFIXES):
            continue
        if line.startswith("+") or line.startswith("-"):
            changed.append(line)
        elif line.startswith(" "):
            # 空格开头 = 上下文行（保留，帮助模型理解变更所处位置）
            context.append(line)
        # 其余非常规补丁行（理论上不应出现）直接忽略
    return changed, context


def build_commit_text(
    commit_message: Optional[str],
    files: Iterable[FileDiffLike],
    max_chars: int = TEXT_MAX_CHARS,
) -> BuiltCommitText:
    """构建单条训练文本（可解释截断：先改动行，后上下文行）。"""
    budget = max(512, int(max_chars))
    used = 0
    truncated = False
    skipped_binary = 0
    skipped_path = 0
    total_changed = 0
    total_context = 0

    sections: List[str] = []

    # 1) [COMMIT] 段（为空则整段省略，只用 Diff）
    msg = _normalize(commit_message)
    if msg:
        if len(msg) > MESSAGE_MAX_CHARS:
            msg = msg[:MESSAGE_MAX_CHARS].rstrip()
            truncated = True
        commit_block = "[COMMIT]\n" + msg
        sections.append(commit_block)
        used += len(commit_block) + 2

    # 2) 逐文件收集：先改动行（高优先级），上下文行延后补
    blocks: List[List[str]] = []          # 每文件最终行（header + changed + context 追加位）
    pending_context: List[Tuple[int, str]] = []  # (block 下标, 上下文行)

    def _try_append(line: str, block_idx: Optional[int] = None) -> bool:
        nonlocal used, truncated
        # 计入换行符 1 个
        if used + len(line) + 1 > budget:
            truncated = True
            return False
        used += len(line) + 1
        if block_idx is not None:
            blocks[block_idx].append(line)
        return True

    for f in files:
        path = (f.path or "").strip()
        if not path:
            skipped_binary += 1
            continue
        if is_excluded_path(path):
            skipped_path += 1
            continue
        # 无文本补丁（二进制识别）或二进制后缀
        if not f.diff_text or is_binary_path(path):
            skipped_binary += 1
            continue

        changed, context = split_patch_lines(f.diff_text)
        if not changed and not context:
            # 纯重命名 / 模式变更等没有任何可学内容
            skipped_binary += 1
            continue

        # 预算已耗尽：后续文件全部计入截断
        if used >= budget:
            truncated = True
            total_changed += len(changed)
            total_context += len(context)
            continue

        idx = len(blocks)
        header = f"[FILE]\n{path}\n[DIFF]"
        if used + len(header) + 2 > budget:
            truncated = True
            total_changed += len(changed)
            total_context += len(context)
            continue
        blocks.append([header])
        used += len(header) + 2

        # 2.1) 改动行优先
        for line in changed:
            if not _try_append(line, idx):
                break
            total_changed += 1
        # 上下文排队，第二轮再补
        for line in context:
            pending_context.append((idx, line))

    # 2.2) 上下文行按文件顺序回填（追加到各 block 改动行之后）直到预算耗尽
    consumed_context = 0
    for idx, line in pending_context:
        if not _try_append(line, idx):
            truncated = True
            break
        consumed_context += 1
    total_context = consumed_context
    if consumed_context < len(pending_context):
        truncated = True

    for block in blocks:
        # block[0] 是 header，其后至少要有内容才输出该文件段
        if len(block) > 1:
            sections.append("\n".join(block))

    text = "\n".join(sections) if sections else ""
    used_files = sum(1 for b in blocks if len(b) > 1)

    return BuiltCommitText(
        text=text,
        text_chars=len(text),
        used_files=used_files,
        skipped_binary=skipped_binary,
        skipped_path=skipped_path,
        truncated=truncated,
        changed_lines=total_changed,
        context_lines=total_context,
    )
