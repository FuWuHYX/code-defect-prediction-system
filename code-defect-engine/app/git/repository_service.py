"""Git 仓库同步服务：基于 GitPython 实现 Clone / Pull。

行为：
- 目标目录不存在：clone 指定分支；
- 目标目录已存在且为有效 Git 仓库：fetch -> checkout 分支 -> pull；
- 成功返回 HEAD hash、当前分支、本地路径与操作类型（CLONE/PULL）；
- 无效地址、网络异常、分支不存在、本地目录非 Git 仓库等均转换为
  RepositorySyncError，由 API 层统一返回 FAILED，不向进程外抛异常。
"""

import os
import re
import subprocess
import sys
from urllib.parse import urlsplit

from git import GitCommandError, InvalidGitRepositoryError, Repo
from git.exc import NoSuchPathError

from app.core.config import settings
from app.core.logger import get_logger
from app.git.git_utils import is_git_repository, resolve_repo_dir
from app.schemas.repository_schema import RepositorySyncData

logger = get_logger(__name__)

# 禁止 Git 在无认证 / 404 时进入交互式凭据提示而挂起
_NO_PROMPT_ENV = {"GIT_TERMINAL_PROMPT": "0"}

# 仅允许的仓库地址协议（远程仓库）
_ALLOWED_URL_SCHEMES = ("http", "https")

# 本机绝对路径 / UNC 路径特征（Windows 盘符、Unix 根路径、\\server\share）
_ABSOLUTE_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\)")

# 分支名安全格式：字母数字开头，仅允许 字母数字 . _ / -，总长 <= 255
_BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")

# Git 超时错误特征（GitPython kill_after_timeout / 系统层超时）
_TIMEOUT_HINTS = ("exceeded timeout", "timed out", "timeout")

# 分支相关错误特征
_BRANCH_ERROR_HINTS = (
    "pathspec",
    "did not match any file",
    "couldn't find remote ref",
    "could not find remote branch",
    "remote branch",
    "unknown revision",
)

# 网络 / 地址相关错误特征
_NETWORK_ERROR_HINTS = (
    "could not resolve host",
    "failed to connect",
    "connection timed out",
    "couldn't connect",
    "unable to access",
    "network is unreachable",
    "repository not found",
    "authentication failed",
    "the requested url returned error",
)


class RepositorySyncError(RuntimeError):
    """仓库同步业务错误，消息可直接返回给调用方。

    error_code 为可枚举的业务错误码，由 API 层透传给调用方，
    调用方按错误码分支处理，禁止依赖 message 文本。
    """

    error_code = "GIT_SYNC_FAILED"


class InvalidRepositoryUrlError(RepositorySyncError):
    """仓库地址非法（协议 / 主机 / 本地路径等不符合白名单）。"""

    error_code = "INVALID_REPOSITORY_URL"


class InvalidBranchError(RepositorySyncError):
    """分支名非法（空、控制字符、路径穿越等）。"""

    error_code = "INVALID_BRANCH"


class GitTimeoutError(RepositorySyncError):
    """Git 操作超时（clone / fetch / pull 超出 GIT_TIMEOUT）。"""

    error_code = "GIT_TIMEOUT"



def _success(local_rel_path: str, branch: str, head_hash: str, operation: str) -> RepositorySyncData:
    return RepositorySyncData(
        status="SUCCESS",
        local_path=local_rel_path,
        branch=branch,
        head_hash=head_hash,
        operation=operation,
    )


def _classify_git_error(error: GitCommandError) -> str:
    """把 Git 命令错误归类为对调用方友好的中文信息。"""
    detail = (error.stderr or error.stdout or str(error)).strip()
    low = detail.lower()

    if any(hint in low for hint in _BRANCH_ERROR_HINTS):
        return f"分支不存在或无法切换：{_tail(detail)}"
    if any(hint in low for hint in _NETWORK_ERROR_HINTS):
        return f"仓库地址无效或网络不可达：{_tail(detail)}"
    return f"Git 命令执行失败：{_tail(detail)}"


def _tail(text: str, limit: int = 300) -> str:
    text = text.replace("\n", " ").strip()
    return text if len(text) <= limit else text[-limit:]


def _build_result_path(dir_name: str) -> str:
    """与请求契约一致的相对路径表示。"""
    return f"./repositories/{dir_name}"


def _has_control_chars(text: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in text)


def _validate_repository_url(repository_url: str) -> str:
    """仓库地址白名单校验（不做任何 shell 调用）。

    默认只允许 http:// 与 https://；
    显式拒绝 file:// / ssh:// / git:// / ftp:// 等协议、UNC 路径与本机绝对路径，
    并可选按 ENGINE_ALLOWED_REPO_HOSTS 限制域名。
    ENGINE_ALLOW_LOCAL_REPO_URLS=true 时额外放行本机路径（仅供离线单元测试）。
    """
    raw = (repository_url or "").strip()
    if not raw:
        raise InvalidRepositoryUrlError("仓库地址不能为空")
    if _has_control_chars(raw):
        raise InvalidRepositoryUrlError("仓库地址包含非法控制字符")
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise InvalidRepositoryUrlError("不允许使用 UNC 路径作为仓库地址")

    if _ABSOLUTE_PATH_RE.match(raw) or raw.lower().startswith("file:"):
        if settings.ALLOW_LOCAL_REPO_URLS:
            return raw
        raise InvalidRepositoryUrlError(
            "不允许使用本机路径 / file:// 作为仓库地址，仅支持 http(s):// 远程仓库"
        )

    parsed = urlsplit(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_URL_SCHEMES:
        raise InvalidRepositoryUrlError(
            f"仓库地址协议不受支持（仅允许 http:// 与 https://）："
            f"{scheme or '缺少协议'}"
        )
    host = (parsed.hostname or "").lower()
    if not host:
        raise InvalidRepositoryUrlError("仓库地址缺少主机名")
    if settings.ALLOWED_REPO_HOSTS and host not in settings.ALLOWED_REPO_HOSTS:
        raise InvalidRepositoryUrlError(f"仓库域名不在允许列表内：{host}")
    return raw


def _validate_branch(branch: str) -> str:
    """分支名安全格式校验（不调用 shell，杜绝选项注入与路径穿越）。"""
    raw = (branch or "").strip()
    if not raw:
        raise InvalidBranchError("分支名不能为空")
    if _has_control_chars(raw):
        raise InvalidBranchError("分支名包含控制字符")
    if len(raw) > 255:
        raise InvalidBranchError("分支名过长（超过 255 字符）")
    if not _BRANCH_PATTERN.match(raw):
        raise InvalidBranchError(
            f"分支名格式非法：{raw!r}，仅允许字母、数字、. _ / -"
        )
    if ".." in raw or "//" in raw or "@{" in raw \
            or raw.endswith("/") or raw.endswith(".") or raw.endswith(".lock"):
        raise InvalidBranchError(f"分支名格式非法：{raw!r}")
    return raw


def _is_timeout_error(detail: str) -> bool:
    low = detail.lower()
    return any(hint in low for hint in _TIMEOUT_HINTS)


# GitPython 的 kill_after_timeout 依赖 POSIX 信号，Windows 上直接报错
# （"kill_after_timeout" feature is not supported on Windows.），
# 因此 Windows 改用 subprocess 硬超时保证 clone/fetch/pull 不会无限挂起。
_SUPPORTS_KILL_AFTER_TIMEOUT = sys.platform != "win32"


def _run_git_with_timeout(args: list, cwd=None) -> None:
    """用 subprocess 执行 git 并施加硬超时（GIT_TIMEOUT）。

    - 超时：kill 子进程并抛 GitTimeoutError（GIT_TIMEOUT），绝不让请求无限挂起；
    - git 返回非 0：抛 GitCommandError，交由 sync_repository 统一归类；
    - 不使用 shell，参数以列表传递，杜绝命令注入。
    """
    cmd = ["git", *args]
    try:
        subprocess.run(
            cmd,
            cwd=cwd,
            env={**os.environ, **_NO_PROMPT_ENV},
            capture_output=True,
            text=True,
            timeout=settings.GIT_TIMEOUT,
            check=True,
        )
    except subprocess.TimeoutExpired as e:
        logger.warning("git command timeout timeout=%ss cmd=%s",
                       settings.GIT_TIMEOUT, " ".join(map(str, cmd[:3])))
        raise GitTimeoutError(
            f"Git 操作超时（超过 {settings.GIT_TIMEOUT} 秒）：请检查网络或仓库规模"
        ) from e
    except subprocess.CalledProcessError as e:
        raise GitCommandError(cmd, e.returncode, stderr=e.stderr, stdout=e.stdout) from e
    except FileNotFoundError as e:
        raise RepositorySyncError("未找到 git 命令，请确认已安装 Git 并加入 PATH") from e


def sync_repository(project_id: int, repository_url: str, branch: str, local_path: str) -> RepositorySyncData:
    """执行仓库同步，任何失败都抛出 RepositorySyncError。"""
    repository_url = _validate_repository_url(repository_url)
    branch = _validate_branch(branch)

    target_dir = resolve_repo_dir(local_path)
    dir_name = target_dir.name
    result_path = _build_result_path(dir_name)

    # 统一根目录（repositories/）
    target_dir.parent.mkdir(parents=True, exist_ok=True)

    try:
        if target_dir.exists():
            data = _pull_existing(target_dir, branch, result_path)
            logger.info(
                "repository PULL success project_id=%s branch=%s head=%s path=%s",
                project_id, data.branch, data.head_hash, result_path,
            )
            return data

        data = _clone_new(repository_url, branch, target_dir, result_path)
        logger.info(
            "repository CLONE success project_id=%s branch=%s head=%s path=%s",
            project_id, data.branch, data.head_hash, result_path,
        )
        return data

    except RepositorySyncError:
        raise
    except InvalidGitRepositoryError:
        raise RepositorySyncError(f"本地目录不是有效的 Git 仓库：{result_path}")
    except NoSuchPathError as e:
        raise RepositorySyncError(f"仓库地址无效或路径不存在：{e}") from e
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip()
        if _is_timeout_error(detail):
            # 超大仓库 / 网络无响应：明确超时错误，绝不无限挂起请求
            logger.warning(
                "repository sync timeout project_id=%s timeout=%ss", project_id, settings.GIT_TIMEOUT
            )
            raise GitTimeoutError(
                f"Git 操作超时（超过 {settings.GIT_TIMEOUT} 秒）：请检查网络或仓库规模"
            ) from e
        raise RepositorySyncError(_classify_git_error(e)) from e
    except OSError as e:
        # 文件系统权限 / 磁盘 / 网络层（含部分连接异常）错误
        raise RepositorySyncError(f"仓库同步发生系统错误：{e}") from e
    except Exception as e:  # noqa: BLE001 - 同步链路兜底，绝不允许异常击穿服务
        logger.exception("repository sync unexpected error project_id=%s", project_id)
        raise RepositorySyncError(f"仓库同步发生未知错误：{e}") from e


def _clone_new(repository_url: str, branch: str, target_dir, result_path: str) -> RepositorySyncData:
    logger.info("cloning repository url=%s branch=%s -> %s", repository_url, branch, target_dir)
    if _SUPPORTS_KILL_AFTER_TIMEOUT:
        env = {**os.environ, **_NO_PROMPT_ENV}
        repo = Repo.clone_from(
            repository_url, target_dir, branch=branch, env=env,
            kill_after_timeout=settings.GIT_TIMEOUT,
        )
        return _read_head(repo, result_path, "CLONE")

    # Windows 等平台 GitPython 不支持 kill_after_timeout，改用 subprocess 硬超时
    _run_git_with_timeout(
        ["clone", "-v", "--branch", branch, "--", repository_url, str(target_dir)]
    )
    return _read_head(Repo(target_dir), result_path, "CLONE")


def _pull_existing(target_dir, branch: str, result_path: str) -> RepositorySyncData:
    if not is_git_repository(target_dir):
        raise InvalidGitRepositoryError(target_dir)

    repo = Repo(target_dir, search_parent_directories=False)

    if not repo.remotes:
        raise RepositorySyncError(f"本地仓库未配置远程地址：{result_path}")

    logger.info("pulling repository path=%s branch=%s", target_dir, branch)
    if _SUPPORTS_KILL_AFTER_TIMEOUT:
        with repo.git.custom_environment(**_NO_PROMPT_ENV):
            repo.remotes.origin.fetch(prune=True, kill_after_timeout=settings.GIT_TIMEOUT)
            # 分支不存在时此处抛 GitCommandError（pathspec / remote ref）
            repo.git.checkout(branch, kill_after_timeout=settings.GIT_TIMEOUT)
            repo.remotes.origin.pull(kill_after_timeout=settings.GIT_TIMEOUT)
    else:
        # 与上面等价的三步，改用 subprocess 硬超时（Windows 不支持 kill_after_timeout）
        _run_git_with_timeout(["fetch", "--prune", "origin"], cwd=target_dir)
        _run_git_with_timeout(["checkout", branch], cwd=target_dir)
        _run_git_with_timeout(["pull", "origin", branch], cwd=target_dir)

    return _read_head(repo, result_path, "PULL")


def _read_head(repo: Repo, result_path: str, operation: str) -> RepositorySyncData:
    head_hash = repo.head.commit.hexsha
    if repo.head.is_detached:
        current_branch = repo.git.rev_parse("--abbrev-ref", "HEAD")
    else:
        current_branch = repo.active_branch.name
    return _success(result_path, current_branch, head_hash, operation)


def repositories_root() -> str:
    """暴露统一仓库根目录，便于排查。"""
    return settings.REPOSITORIES_DIR
