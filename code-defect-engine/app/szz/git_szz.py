"""SZZ 的 Git 原子操作：Fix Diff 旧代码行提取 + 父版本批量 blame。

- Diff 显式使用 `--unified=0`：hunk 头 `@@ -a,b +c,d @@` 给出删除行在父版本
  的精确行号；复用 app.git.diff_parser 的 -z --raw 解析保证 change_type /
  RENAME 路径与补丁块严格按序配对（同一套既有实现，不写第二套）；
- blame 对同一文件只启动一次 git 子进程（--porcelain -w），按行号映射，
  绝不对每行单独起进程；
- RENAME 一律 blame 父版本的旧路径；全文件 DELETE 由调用方跳过；
- Git 二进制识别沿用 "Binary files ... differ"。
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from git import GitCommandError, Repo

from app.core.logger import get_logger
from app.git.diff_parser import _is_binary_patch, _read_raw_entries
from app.szz.szz_config import (
    SZZ_BLAME_DETECT_MOVES,
    SZZ_BLAME_IGNORE_WHITESPACE,
    SZZ_RENAME_SIMILARITY,
)
from app.szz.line_rules import (
    LINE_BLANK,
    LINE_CODE,
    LINE_COMMENT,
    LINE_WS_ONLY,
    classify_deleted_line,
    normalize_ws,
)

logger = get_logger(__name__)

EMPTY_TREE_HASH = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_BLAME_HEADER_RE = re.compile(r"^([0-9a-f]{40}) (\d+) (\d+)(?: (\d+))?$")


def _safe_text(value: str) -> str:
    """Git 历史中可能存在非 UTF-8 字节（GitPython 以 surrogate 透传），
    在边界统一替换，避免污染缓存 JSON / CSV 导致整提交失败。"""
    return value.encode("utf-8", errors="replace").decode("utf-8")


class SzzGitError(RuntimeError):
    """SZZ Git 操作失败（diff / blame）。调用方按文件/提交隔离，不允许中断整批。"""


@dataclass
class DeletedLine:
    parent_line: int          # 删除行在父版本中的行号（blame 目标行）
    content: str              # 去掉前导 '-' 的原始内容
    line_type: str            # CODE / COMMENT / BLANK / WHITESPACE_ONLY
    hunk_header: str          # 所属 hunk 头（人工复核定位）


@dataclass
class FileChange:
    old_path: Optional[str]
    new_path: Optional[str]
    change_type: str          # ADD / MODIFY / DELETE / RENAME
    is_binary: bool
    deleted: List[DeletedLine] = field(default_factory=list)

    @property
    def blame_path(self) -> Optional[str]:
        """blame 必须使用父版本路径：RENAME/DELETE 用旧路径。"""
        return self.old_path or self.new_path


@dataclass
class BlameRecord:
    line: int
    sha: str
    boundary: bool
    author: str
    committer_time: int


# ---------------------------------------------------------------
# Fix Diff：提取旧代码删除行
# ---------------------------------------------------------------

def _patch_chunks_u0(repo: Repo, base: str, target: str) -> List[str]:
    # B-SZZ：-M<相似度>% 显式开启重命名/移动检测（默认 50%，与 raw entries 对齐）
    rename_opt = f"-M{int(SZZ_RENAME_SIMILARITY)}%"
    text = _safe_text(repo.git.diff(
        base, target, rename_opt, "--no-ext-diff", "--unified=0"))
    if not text:
        return []
    chunks: List[str] = []
    current: List[str] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current:
                chunks.append("".join(current))
            current = [line]
        elif current:
            current.append(line)
    if current:
        chunks.append("".join(current))
    return chunks


def _parse_chunk_deleted(chunk: str, file_path_for_type: str) -> List[DeletedLine]:
    """解析单文件 -U0 补丁，输出删除行（带父版本行号、行类型、hunk 头）。

    whitespace-only 判定：同 hunk 内删除行 normalize 后能在新增行
    multiset 中配对，则视为纯格式变化（如 -old / +old 仅空格差异）。
    """
    deleted: List[DeletedLine] = []
    hunk_header = ""
    old_line = 0
    pending_del: List[tuple] = []   # (parent_line, content)
    added_norm: Counter = Counter()

    def flush_hunk():
        nonlocal pending_del, added_norm
        for parent_line, content in pending_del:
            norm = normalize_ws(content)
            ws_only = False
            if norm and added_norm.get(norm, 0) > 0:
                added_norm[norm] -= 1
                ws_only = True
            line_type = classify_deleted_line(content, file_path_for_type, ws_only)
            deleted.append(DeletedLine(parent_line, content, line_type, hunk_header))
        pending_del = []
        added_norm = Counter()

    for raw in chunk.splitlines():
        if raw.startswith("@@"):
            flush_hunk()
            end = raw.find(" @@", 3)
            hunk_header = raw if end < 0 else raw[: end + 3]
            m = _HUNK_RE.match(raw)
            old_line = int(m.group(1)) if m else 0
            continue
        if raw.startswith("\\"):
            # "\ No newline at end of file"
            continue
        if raw.startswith("---") or raw.startswith("+++"):
            continue
        if raw.startswith("-"):
            pending_del.append((old_line, raw[1:]))
            old_line += 1
        elif raw.startswith("+"):
            norm = normalize_ws(raw[1:])
            if norm:
                added_norm[norm] += 1
        elif raw.startswith(" "):
            # -U0 理论上无上下文；兼容 git 版本差异
            old_line += 1
    flush_hunk()
    return deleted


def get_fix_file_changes(repo: Repo, parent_sha: str, fix_sha: str) -> List[FileChange]:
    """解析 Fix Commit 相对父版本的全部文件变更（含删除行父版本行号）。"""
    base = parent_sha or EMPTY_TREE_HASH
    try:
        raw_entries = _read_raw_entries(repo, base, fix_sha)
        chunks = _patch_chunks_u0(repo, base, fix_sha)
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip().replace("\n", " ")
        raise SzzGitError(f"git diff 失败 fix={fix_sha[:8]}: {detail[-300:]}") from e

    if len(raw_entries) != len(chunks):
        logger.warning(
            "raw entries (%d) != patch chunks (%d) fix=%s，按序配对",
            len(raw_entries), len(chunks), fix_sha[:8],
        )

    changes: List[FileChange] = []
    for idx, entry in enumerate(raw_entries):
        old_path, new_path = entry.paths()
        old_path = _safe_text(old_path) if old_path else old_path
        new_path = _safe_text(new_path) if new_path else new_path
        change_type = entry.change_type()
        chunk = chunks[idx] if idx < len(chunks) else ""
        is_binary = _is_binary_patch(chunk)
        type_path = old_path or new_path or ""
        deleted = (
            [] if is_binary or change_type == "ADD"
            else _parse_chunk_deleted(chunk, type_path)
        )
        changes.append(FileChange(
            old_path=old_path, new_path=new_path, change_type=change_type,
            is_binary=is_binary, deleted=deleted,
        ))
    return changes


# ---------------------------------------------------------------
# 父版本批量 blame
# ---------------------------------------------------------------

def blame_parent_file(
    repo: Repo,
    parent_sha: str,
    file_path: str,
    *,
    ignore_whitespace: bool = SZZ_BLAME_IGNORE_WHITESPACE,
    detect_moves: bool = SZZ_BLAME_DETECT_MOVES,
) -> Dict[int, BlameRecord]:
    """一次性 blame 父版本某文件全部行，返回 {父版本行号: 记录}。

    B-SZZ 选项：
    - ignore_whitespace=True 加 ``-w``：忽略空白差异，格式重排不再误报；
    - detect_moves=True 加 ``-M``：文件内/文件间移动或复制的行归属原始提交，
      降低纯搬运行被当作“新引入缺陷行”的噪声。
    porcelain 流：每个被标注行固定输出“头行 + 元信息块(仅首次) + TAB内容行”，
    元信息按 sha 缓存复用；行首 `^` 表示边界提交（根提交）。
    """
    blame_args = []
    if ignore_whitespace:
        blame_args.append("-w")
    if detect_moves:
        blame_args.append("-M")
    blame_args += ["--porcelain", parent_sha, "--", file_path]
    try:
        out = _safe_text(repo.git.blame(*blame_args))
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip().replace("\n", " ")
        raise SzzGitError(
            f"git blame 失败 parent={parent_sha[:8]} file={file_path}: {detail[-300:]}"
        ) from e

    records: Dict[int, BlameRecord] = {}
    sha_meta: Dict[str, dict] = {}
    cur_sha: Optional[str] = None
    cur_boundary = False
    cur_final: Optional[int] = None
    cur_meta: dict = {}

    for raw in out.splitlines():
        if raw.startswith("\t"):
            if cur_sha is not None and cur_final is not None:
                records[cur_final] = BlameRecord(
                    line=cur_final, sha=cur_sha, boundary=cur_boundary,
                    author=cur_meta.get("author", ""),
                    committer_time=int(cur_meta.get("committer-time", 0) or 0),
                )
            continue
        if raw.startswith("^"):
            boundary = True
            raw = raw[1:]
        else:
            boundary = False
        m = _BLAME_HEADER_RE.match(raw)
        if m:
            # porcelain 头：<sha> <orig-line> <final-line> [<num>]
            # -w 时 orig/final 可能不同；hunk 行号对应父版本文件实际行号 -> final
            cur_sha = m.group(1)
            cur_final = int(m.group(3))
            cur_boundary = boundary
            cur_meta = sha_meta.setdefault(cur_sha, {})
            continue
        # 元信息行（author / committer-time / summary / filename ...）
        if " " in raw and cur_sha is not None:
            key, _, val = raw.partition(" ")
            if key in ("author", "committer-time"):
                cur_meta[key] = val
    return records


def root_commit_shas(repo: Repo, rev: str = "HEAD") -> frozenset:
    try:
        out = repo.git.rev_list("--max-parents=0", rev)
    except GitCommandError:
        return frozenset()
    return frozenset(s for s in out.splitlines() if s)


def merge_commit_shas(repo: Repo, rev: str = "HEAD") -> frozenset:
    try:
        out = repo.git.rev_list("--merges", rev)
    except GitCommandError:
        return frozenset()
    return frozenset(s for s in out.splitlines() if s)


def open_repo(repo_dir) -> Repo:
    path = Path(repo_dir)
    if not path.exists():
        raise SzzGitError(f"本地仓库目录不存在：{path}")
    try:
        return Repo(path, search_parent_directories=False)
    except Exception as e:  # noqa: BLE001
        raise SzzGitError(f"打开 Git 仓库失败：{path} ({e})") from e
