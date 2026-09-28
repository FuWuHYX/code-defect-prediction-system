"""Commit 语义输入文本构建。

喂给 CodeBERT 的输入由三部分组成（与需求口径一致）：
    1. Commit Message（提交意图）
    2. 修改文件路径列表（变更位置）
    3. Git Diff 中的有效代码内容（仅 +/- 真实改动行）

严格不喂入无意义元信息：
    diff --git / index / +++ / --- / @@ / new file mode / \\ No newline ...
二进制文件只保留路径，不读取、不生成文本内容（沿用 diff_parser 的识别结果）。

超长保护（双保险，任何情况下不允许崩溃）：
    1. 字符预算截断：message / 路径 / 代码分别限额，超出部分截断并标记 truncated；
    2. Tokenizer 截断：编码侧 truncation=True + max_length=512 兜底。

根提交（无父提交）由 diff_parser 与空树比较，天然支持。
"""

from dataclasses import dataclass
from typing import List, Optional

from git import BadName, InvalidGitRepositoryError, Repo
from git.exc import GitCommandError

from app.core.config import settings
from app.core.logger import get_logger
from app.git.diff_parser import DiffParseError, parse_commit_diff
from app.git.git_utils import UnsafeRepositoryPathError, is_git_repository, resolve_repo_dir

logger = get_logger(__name__)

# 语义文本构建逻辑版本：调整构建/清洗口径时递增，使旧 Embedding 缓存自动失效
SEMANTIC_TEXT_VERSION = "v1"

# 字符预算（按英文代码约 4 字符/token 估算，最终仍由 Tokenizer 512 硬截断兜底）
MESSAGE_MAX_CHARS = 400
PATHS_MAX_CHARS = 800
CODE_MAX_CHARS_DEFAULT = settings.CODEBERT_MAX_LENGTH * 4

TRUNCATED_MARK = "...(truncated)"


class SemanticTextError(RuntimeError):
    """语义文本构建失败（仓库无效 / Commit 不存在等），消息可直接返回调用方。"""


@dataclass
class CommitSemanticText:
    """单个 Commit 的语义文本及构建元信息。"""

    commit_hash: str
    text: str
    truncated: bool = False
    changed_files: int = 0
    binary_files: int = 0
    text_chars: int = 0

    def summary(self) -> str:
        return (
            f"commit={self.commit_hash[:10]} files={self.changed_files} "
            f"binary={self.binary_files} chars={self.text_chars} truncated={self.truncated}"
        )


def build_commit_text(local_path: str, commit_hash: str,
                      code_max_chars: Optional[int] = None) -> CommitSemanticText:
    """构建单个 Commit 的 CodeBERT 输入文本。

    raises SemanticTextError: 仓库无效 / Commit 不存在 / Git 读取失败。
    """
    if not local_path or not local_path.strip():
        raise SemanticTextError("localPath 不能为空")
    if not commit_hash or not commit_hash.strip():
        raise SemanticTextError("commitHash 不能为空")

    code_budget = CODE_MAX_CHARS_DEFAULT if code_max_chars is None else max(0, int(code_max_chars))

    # 1. Diff（内部已处理：根提交空树对比、二进制识别、重命名、元信息剥离）
    try:
        diff = parse_commit_diff(local_path, commit_hash)
    except (DiffParseError, UnsafeRepositoryPathError) as e:
        raise SemanticTextError(str(e)) from e

    # 2. Commit Message（只读元数据，不触碰 blob 流）
    message = _read_commit_message(local_path, commit_hash)

    # 3. 文件路径列表（新路径优先，DELETE 用旧路径）
    paths: List[str] = []
    for f in diff.files:
        p = f.new_file_path or f.old_file_path
        if p:
            paths.append(p)
    binary_count = sum(1 for f in diff.files if f.diff_text is None)

    # 4. 分块拼装，按字符预算截断
    truncated = False

    msg_part, msg_cut = _cap_text(_normalize(message), MESSAGE_MAX_CHARS)
    truncated = truncated or msg_cut

    path_lines = [f"file: {p}" for p in paths]
    paths_block, paths_cut = _cap_lines(path_lines, PATHS_MAX_CHARS)
    truncated = truncated or paths_cut

    code_parts: List[str] = []
    used = 0
    code_cut = False
    for f in diff.files:
        if f.diff_text is None:
            # 二进制文件：路径已在文件列表中，不进入代码段
            continue
        path = f.new_file_path or f.old_file_path or f.file_name or "unknown"
        header = f"{f.change_type or 'MODIFY'} {path}"
        code_lines = _extract_code_lines(f.diff_text)
        block_lines = [header] + code_lines
        block_text, block_cut = _cap_lines(block_lines, max(0, code_budget - used))
        if block_text:
            code_parts.append(block_text)
            used += len(block_text) + 1
        # 当前块被截断（预算耗尽或块本身超长）→ 整体标记截断
        if block_cut or used >= code_budget:
            code_cut = True
            break
    truncated = truncated or code_cut

    # 5. 组装最终文本（段落语义清晰，且保证非空）
    sections = []
    if msg_part.strip():
        sections.append(msg_part.strip())
    if paths_block.strip():
        sections.append("changed files:\n" + paths_block)
    if code_parts:
        sections.append("code changes:\n" + "\n".join(code_parts))
    if not sections:
        sections.append("(no textual diff)")

    text = "\n\n".join(sections)
    if truncated and TRUNCATED_MARK not in text:
        text = text.rstrip() + "\n" + TRUNCATED_MARK

    result = CommitSemanticText(
        commit_hash=commit_hash,
        text=text,
        truncated=truncated,
        changed_files=len(diff.files),
        binary_files=binary_count,
        text_chars=len(text),
    )
    logger.info("semantic text built: %s", result.summary())
    return result


def _read_commit_message(local_path: str, commit_hash: str) -> str:
    """读取 Commit Message（只读提交元数据）。"""
    target_dir = resolve_repo_dir(local_path)
    if not target_dir.exists() or not is_git_repository(target_dir):
        raise SemanticTextError(f"本地仓库不存在或不是有效的 Git 仓库：{local_path}")

    repo = None
    try:
        repo = Repo(target_dir, search_parent_directories=False)
        commit = repo.commit(commit_hash)
        return commit.message or ""
    except UnsafeRepositoryPathError as e:
        raise SemanticTextError(str(e)) from e
    except (BadName, ValueError, IndexError) as e:
        raise SemanticTextError(f"Commit 不存在：{commit_hash}") from e
    except InvalidGitRepositoryError as e:
        raise SemanticTextError(f"本地目录不是有效的 Git 仓库：{local_path}") from e
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip().replace("\n", " ")
        raise SemanticTextError(f"读取 Commit Message 失败：{detail[-300:]}") from e
    finally:
        if repo is not None:
            repo.close()


def _extract_code_lines(diff_text: str) -> List[str]:
    """从单文件补丁中抽取有效代码改动行（+/- 开头，排除 +++/--- 文件头）。

    同时丢弃：diff --git / index / @@ / new file mode / deleted file mode /
    similarity index / \\ No newline at end of file 等元信息行。
    """
    lines: List[str] = []
    for raw in diff_text.splitlines():
        line = raw.rstrip("\r")
        if not line:
            continue
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+") or line.startswith("-"):
            lines.append(line)
    return lines


def _normalize(text: str) -> str:
    """规整空白：去除行尾回车，合并多余空行，保留提交信息可读性。"""
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def _cap_text(text: str, max_chars: int) -> tuple[str, bool]:
    """按字符数截断文本，返回 (文本, 是否发生截断)。"""
    if max_chars <= 0:
        return "", bool(text)
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars].rstrip() + " " + TRUNCATED_MARK, True


def _cap_lines(lines: List[str], max_chars: int) -> tuple[str, bool]:
    """逐行拼接到字符预算内，返回 (拼接文本, 是否发生截断)。"""
    if max_chars <= 0:
        return "", bool(lines)
    picked: List[str] = []
    used = 0
    cut = False
    for line in lines:
        extra = len(line) + (1 if picked else 0)
        if used + extra <= max_chars:
            picked.append(line)
            used += extra
            continue
        # 预算耗尽：首行超长时至少保留截断前缀，保证仍有代码信号
        remaining = max(0, max_chars - used - (1 if picked else 0))
        if remaining > 0:
            picked.append(line[:remaining].rstrip() + " " + TRUNCATED_MARK)
        cut = True
        break
    if not cut and len(picked) < len(lines):
        cut = True
    return "\n".join(picked), cut
