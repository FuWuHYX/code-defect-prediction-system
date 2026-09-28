"""Git Commit Diff 解析服务：基于 git diff 原生命令提取修改文件与补丁。

不直接使用 GitPython 的 commit.diff()：其 change_type 在 create_patch 模式下
可能为 None 且方向易混淆。这里显式执行：
    git diff <base> <target> -M -z --raw      # 权威的变更状态与精确路径
    git diff <base> <target> -M               # 全量文本补丁，按文件分块解析
两者使用相同参数，文件顺序一致，按序配对。

本阶段约定：
- Merge Commit 与上一阶段一致，只与【第一父提交】比较；
- 首个 Commit（无父提交）与 Git 空树比较，不报错；
- change_type 统一为 ADD / MODIFY / DELETE / RENAME；
- 二进制文件（图片 / jar / zip / exe / class / pdf 等，由 Git 通过内容中的
  NUL 字节自动识别）补丁中只有 "Binary files ... differ"，
  不生成文本 diff：diffText=None、行数为 0，避免 UnicodeDecodeError / 内存问题；
- 行数只认真正的内容行（+/- 开头），严格排除 +++/--- 文件头，
  @@ 块头不以 +/- 开头，天然不计入。
"""

import posixpath

from git import GitCommandError, InvalidGitRepositoryError, Repo
from git.exc import BadName

from app.core.logger import get_logger
from app.git.git_utils import is_git_repository, resolve_repo_dir
from app.schemas.diff_schema import CommitDiffResult, CommitFileDiff

logger = get_logger(__name__)

# Git 空树的固定 Hash，用于与根提交比较
EMPTY_TREE_HASH = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

# diffText 单文件大小保护（约 1MB 字符），避免超大补丁拖垮接口
MAX_DIFF_TEXT_CHARS = 1_000_000


class DiffParseError(RuntimeError):
    """Diff 解析业务错误，消息可直接返回给调用方。"""


def parse_commit_diff(local_path: str, commit_hash: str) -> CommitDiffResult:
    """解析指定 Commit 相对其第一父提交（或空树）的文件差异。"""
    if not local_path or not local_path.strip():
        raise DiffParseError("localPath 不能为空")
    if not commit_hash or not commit_hash.strip():
        raise DiffParseError("commitHash 不能为空")

    target_dir = resolve_repo_dir(local_path)
    if not target_dir.exists() or not is_git_repository(target_dir):
        raise DiffParseError(f"本地仓库不存在或不是有效的 Git 仓库：{local_path}")

    repo = None
    try:
        repo = Repo(target_dir, search_parent_directories=False)
        try:
            commit = repo.commit(commit_hash)
        except (BadName, ValueError, IndexError) as e:
            raise DiffParseError(f"Commit 不存在：{commit_hash}") from e

        # 与第一父提交比较；根提交与空树比较（git 对空树 Hash 原生支持）
        base = commit.parents[0].hexsha if commit.parents else EMPTY_TREE_HASH
        target = commit.hexsha

        raw_entries = _read_raw_entries(repo, base, target)
        patch_chunks = _read_patch_chunks(repo, base, target)

        if len(raw_entries) != len(patch_chunks):
            # 理论上不会发生（同参数两次调用顺序与数量一致），记录后继续按序配对，
            # 多出的块/条目各自保底处理，不允许解析整体失败
            logger.warning(
                "raw entries (%d) and patch chunks (%d) mismatch commit=%s",
                len(raw_entries), len(patch_chunks), target,
            )

        files: list[CommitFileDiff] = []
        total_added = 0
        total_deleted = 0

        for idx, entry in enumerate(raw_entries):
            chunk = patch_chunks[idx] if idx < len(patch_chunks) else ""
            is_binary = _is_binary_patch(chunk)
            added, deleted = (0, 0) if is_binary else _count_line_changes(chunk)

            old_path, new_path = entry.paths()
            change_type = entry.change_type()
            path_for_name = new_path or old_path
            file_name = posixpath.basename(path_for_name) if path_for_name else None

            total_added += added
            total_deleted += deleted

            files.append(
                CommitFileDiff(
                    old_file_path=old_path,
                    new_file_path=new_path,
                    file_name=file_name,
                    file_extension=_file_extension(file_name),
                    change_type=change_type,
                    added_lines=added,
                    deleted_lines=deleted,
                    diff_text=None if is_binary else _truncate(chunk),
                )
            )

        logger.info(
            "parsed commit diff commit=%s files=%d +%d -%d binary=%d",
            target, len(files), total_added, total_deleted,
            sum(1 for f in files if f.diff_text is None),
        )

        return CommitDiffResult(
            commit_hash=target,
            added_lines=total_added,
            deleted_lines=total_deleted,
            changed_files=len(files),
            files=files,
        )

    except DiffParseError:
        raise
    except InvalidGitRepositoryError as e:
        raise DiffParseError(f"本地目录不是有效的 Git 仓库：{local_path}") from e
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip().replace("\n", " ")
        raise DiffParseError(f"读取 Git Diff 失败：{detail[-300:]}") from e
    except OSError as e:
        raise DiffParseError(f"读取本地仓库发生系统错误：{e}") from e
    except Exception as e:  # noqa: BLE001 - 兜底，不允许异常击穿 FastAPI
        logger.exception("diff parse unexpected error commit=%s", commit_hash)
        raise DiffParseError(f"Diff 解析发生未知错误：{e}") from e
    finally:
        if repo is not None:
            repo.close()


# ---------------------------------------------------------------------------
# git diff --raw -z 解析
# ---------------------------------------------------------------------------

class _RawEntry:
    """一条 git diff --raw -z 记录。"""

    def __init__(self, status_letter: str, path1: str | None, path2: str | None):
        self.status = status_letter
        self.path1 = path1
        self.path2 = path2

    def change_type(self) -> str:
        if self.status == "A":
            return "ADD"
        if self.status == "D":
            return "DELETE"
        if self.status == "R":
            return "RENAME"
        # M（修改）、T（类型变化）、C（复制）等统一归入 MODIFY
        return "MODIFY"

    def paths(self) -> tuple[str | None, str | None]:
        if self.status == "A":
            return None, self.path1
        if self.status == "D":
            return self.path1, None
        if self.status in ("R", "C"):
            return self.path1, self.path2
        return self.path1, self.path2 or self.path1


def _read_raw_entries(repo: Repo, base: str, target: str) -> list[_RawEntry]:
    """解析 `git diff -M -z --raw base target`。

    -z 格式（NUL 分隔，路径不转义、不加 a/ b/ 前缀）：
        :<oldmode> <newmode> <oldsha> <newsha> <status>[score] NUL <path1> NUL [<path2> NUL]
    """
    out: str = repo.git.diff(base, target, "-M", "-z", "--raw")
    if not out:
        return []

    tokens = out.split("\0")
    entries: list[_RawEntry] = []
    i = 0
    while i < len(tokens):
        header = tokens[i]
        if not header:
            i += 1
            continue
        # 形如 ":100644 100644 abc def R100"
        if not header.startswith(":"):
            i += 1
            continue
        status_field = header.split()[4] if len(header.split()) >= 5 else "M"
        letter = status_field[0].upper()

        path1 = tokens[i + 1] if i + 1 < len(tokens) and tokens[i + 1] else None
        path2 = None
        i += 2
        if letter in ("R", "C"):
            path2 = tokens[i] if i < len(tokens) and tokens[i] else None
            i += 1
        entries.append(_RawEntry(letter, path1, path2))
    return entries


# ---------------------------------------------------------------------------
# git diff 文本补丁分块解析
# ---------------------------------------------------------------------------

def _read_patch_chunks(repo: Repo, base: str, target: str) -> list[str]:
    """读取完整补丁并按 `diff --git ` 边界切分为单文件补丁块。"""
    text: str = repo.git.diff(base, target, "-M", "--no-ext-diff")
    if not text:
        return []

    chunks: list[str] = []
    current: list[str] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current:
                chunks.append("".join(current))
            current = [line]
        else:
            if current:
                current.append(line)
    if current:
        chunks.append("".join(current))
    return chunks


def _is_binary_patch(chunk: str) -> bool:
    """Git 对二进制文件输出 "Binary files ... differ"，不提供文本 hunk。"""
    return "Binary files" in chunk


def _count_line_changes(chunk: str) -> tuple[int, int]:
    """统计单文件补丁中的真实新增 / 删除行数。

    严格排除：
    - `+++ b/file`、`--- a/file`（或 /dev/null）文件头；
    - `@@ ... @@` 块头、`diff --git`、`index`、`new file mode` 等元信息；
    - `\\ No newline at end of file`。
    """
    added = 0
    deleted = 0
    for line in chunk.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            deleted += 1
    return added, deleted


def _truncate(text: str) -> str:
    if len(text) <= MAX_DIFF_TEXT_CHARS:
        return text
    return text[:MAX_DIFF_TEXT_CHARS] + "\n... (diff truncated by engine)"


def _file_extension(file_name: str | None) -> str | None:
    if not file_name:
        return None
    ext = posixpath.splitext(file_name)[1]
    return ext[1:] if ext.startswith(".") else (ext or None)
