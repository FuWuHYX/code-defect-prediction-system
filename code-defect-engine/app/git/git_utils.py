"""Git 仓库操作的通用工具：路径安全清理、仓库校验。

安全约束：
- 所有本地仓库只能落在统一的 repositories/ 根目录内；
- 目录名只允许字母、数字、-、_，禁止 ../、绝对路径、盘符等危险输入。
"""

import re
from pathlib import Path

from git import InvalidGitRepositoryError, Repo

from app.core.config import settings

# 合法仓库目录名：字母 / 数字 / - / _
SAFE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")

# 可接受的相对路径形式：./repositories/{name} 或 repositories/{name}
LOCAL_PATH_PATTERN = re.compile(r"^(?:\./)?repositories/([A-Za-z0-9_-]+)/?$")


class UnsafeRepositoryPathError(ValueError):
    """请求的本地路径未通过安全校验。"""


def sanitize_repo_name(name: str) -> str:
    """校验仓库目录名，只允许字母、数字、-、_。"""
    if not name or not SAFE_NAME_PATTERN.fullmatch(name):
        raise UnsafeRepositoryPathError(
            f"非法的仓库目录名：{name!r}，只允许字母、数字、-、_"
        )
    return name


def resolve_repo_dir(local_path: str) -> Path:
    """把请求中的 localPath 安全映射到 repositories/ 根目录。

    只接受 ./repositories/{name}（或 repositories/{name}）形式，
    目录名白名单为字母、数字、-、_；任何绝对路径、盘符、../ 穿越、
    反斜杠路径一律拒绝，从根本上杜绝目录穿越。
    """
    if not local_path or not local_path.strip():
        raise UnsafeRepositoryPathError("localPath 不能为空")
    if "\\" in local_path:
        raise UnsafeRepositoryPathError(f"非法的本地路径（不允许反斜杠）：{local_path!r}")

    match = LOCAL_PATH_PATTERN.fullmatch(local_path.strip())
    if not match:
        raise UnsafeRepositoryPathError(
            f"非法的本地路径：{local_path!r}，期望形如 ./repositories/{{项目标识}}"
        )
    name = sanitize_repo_name(match.group(1))

    root = Path(settings.REPOSITORIES_DIR).resolve()
    target = (root / name).resolve()

    # 双保险：最终路径必须仍在根目录之内
    if root != target.parent:
        raise UnsafeRepositoryPathError(f"仓库路径越界：{local_path!r}")
    return target


def is_git_repository(path: Path) -> bool:
    """判断目录是否为有效的 Git 工作区。"""
    if not path.is_dir():
        return False
    try:
        Repo(path, search_parent_directories=False)
        return True
    except InvalidGitRepositoryError:
        return False
