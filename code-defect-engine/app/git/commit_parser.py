"""Git Commit 历史解析服务：基于 GitPython 读取分支 Commit 列表。

本阶段只提取 Commit 基础信息（Hash / 作者 / 消息 / 时间 / 第一父提交），
不解析 Diff，不统计新增/删除行数与修改文件数。

Merge Commit 统一策略（全项目一致）：
    不跳过 Merge Commit，但 parent_hash 只记录其【第一父提交】
    （即合入目标分支上的父提交，对应 git log 默认的 first-parent 主线）；
    其余父提交不入库。根提交（无父提交）的 parent_hash 为 null。
"""

from git import GitCommandError, InvalidGitRepositoryError, Repo
from git.exc import BadName

from app.core.logger import get_logger
from app.git.git_utils import is_git_repository, resolve_repo_dir
from app.schemas.commit_schema import CommitData, CommitParseResult

logger = get_logger(__name__)

# 单次读取数量的兜底上限（请求层 pydantic 已限制 5000，这里再保护一次）
HARD_LIMIT = 5000
DEFAULT_LIMIT = 500


class CommitParseError(RuntimeError):
    """Commit 解析业务错误，消息可直接返回给调用方。"""


def parse_commits(project_id: int, local_path: str, branch: str, limit: int) -> CommitParseResult:
    """读取本地仓库指定分支的 Commit 历史（按提交时间倒序）。

    空仓库（分支尚无提交）返回 total=0 / commits=[]，不视为错误；
    路径无效、非 Git 仓库、分支不存在等抛出 CommitParseError。
    """
    if not local_path or not local_path.strip():
        raise CommitParseError("localPath 不能为空")
    if not branch or not branch.strip():
        raise CommitParseError("分支名不能为空")

    safe_limit = _normalize_limit(limit)
    target_dir = resolve_repo_dir(local_path)

    if not target_dir.exists() or not is_git_repository(target_dir):
        raise CommitParseError(f"本地仓库不存在或不是有效的 Git 仓库：{local_path}")

    try:
        repo = Repo(target_dir, search_parent_directories=False)
        if repo.bare:
            raise CommitParseError(f"本地仓库为裸仓库，无法读取 Commit：{local_path}")

        # 空仓库：HEAD 指向未出生分支（unborn branch），没有任何 Commit
        if not repo.head.is_valid():
            logger.info("empty repository, no commits project_id=%s path=%s", project_id, local_path)
            return CommitParseResult(total=0, commits=[])

        # 分支存在性校验（不存在时 GitPython 抛 BadName / GitCommandError）
        try:
            repo.commit(branch)
        except (BadName, ValueError, GitCommandError, IndexError) as e:
            raise CommitParseError(f"分支不存在或无法读取：{branch}") from e

        commits: list[CommitData] = []
        # iter_commits 默认按提交时间倒序（最新在前）
        for commit in repo.iter_commits(rev=branch, max_count=safe_limit):
            # Merge Commit：parents 可能有多个，统一只取第一父提交；根提交为 None
            parent_hash = commit.parents[0].hexsha if commit.parents else None

            committed_dt = commit.committed_datetime
            if committed_dt.tzinfo is not None:
                committed_dt = committed_dt.replace(tzinfo=None)

            commits.append(
                CommitData(
                    commit_hash=commit.hexsha,
                    short_hash=commit.hexsha[:7],
                    parent_hash=parent_hash,
                    author_name=commit.author.name if commit.author else None,
                    author_email=commit.author.email if commit.author else None,
                    committer_name=commit.committer.name if commit.committer else None,
                    commit_message=(commit.message or "").strip() or None,
                    commit_time=committed_dt.strftime("%Y-%m-%dT%H:%M:%S"),
                )
            )

        logger.info(
            "parsed %d commits project_id=%s branch=%s path=%s",
            len(commits), project_id, branch, local_path,
        )
        return CommitParseResult(total=len(commits), commits=commits)

    except CommitParseError:
        raise
    except InvalidGitRepositoryError as e:
        raise CommitParseError(f"本地目录不是有效的 Git 仓库：{local_path}") from e
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip().replace("\n", " ")
        raise CommitParseError(f"读取 Commit 历史失败：{detail[-300:]}") from e
    except OSError as e:
        raise CommitParseError(f"读取本地仓库发生系统错误：{e}") from e
    except Exception as e:  # noqa: BLE001 - 兜底，不允许异常击穿 FastAPI
        logger.exception("commit parse unexpected error project_id=%s", project_id)
        raise CommitParseError(f"Commit 解析发生未知错误：{e}") from e


def _normalize_limit(limit: int) -> int:
    if limit is None or limit < 1:
        return DEFAULT_LIMIT
    return min(limit, HARD_LIMIT)
