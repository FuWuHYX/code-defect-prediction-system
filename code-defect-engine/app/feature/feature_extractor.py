"""Commit 特征提取总编排：代码特征 + 变更行为特征 → 统一特征结果。

链路：
    校验仓库/Commit → 复用 Git Diff 解析（la/ld/nf 独立来自 Git）
    → 代码结构特征（LT / Complexity / MethodCount）
    → 单次祖先历史扫描（NUC / AGE / NDEV / EXP / REXP / SEXP）
"""

import time

from git import GitCommandError, InvalidGitRepositoryError, Repo
from git.exc import BadName

from app.core.logger import get_logger
from app.feature.change_behavior_extractor import extract_behavior_features
from app.feature.code_feature_extractor import extract_code_features
from app.feature.feature_utils import DEFAULT_FEATURE_VERSION
from app.git.diff_parser import parse_commit_diff
from app.git.git_utils import is_git_repository, resolve_repo_dir
from app.schemas.feature_schema import FeatureExtractResult

logger = get_logger(__name__)


class FeatureExtractError(RuntimeError):
    """特征提取业务错误，消息可直接返回给调用方。"""


def extract_features(local_path: str, commit_hash: str,
                     feature_version: str = DEFAULT_FEATURE_VERSION,
                     commit_id: int | None = None) -> FeatureExtractResult:
    if not local_path or not local_path.strip():
        raise FeatureExtractError("localPath 不能为空")
    if not commit_hash or not commit_hash.strip():
        raise FeatureExtractError("commitHash 不能为空")

    target_dir = resolve_repo_dir(local_path)
    if not target_dir.exists() or not is_git_repository(target_dir):
        raise FeatureExtractError(f"本地仓库不存在或不是有效的 Git 仓库：{local_path}")

    started = time.perf_counter()
    logger.info("开始提取 Commit 特征 commit=%s version=%s", commit_hash, feature_version)

    repo = None
    try:
        repo = Repo(target_dir, search_parent_directories=False)
        try:
            commit = repo.commit(commit_hash)
        except (BadName, ValueError, IndexError) as e:
            raise FeatureExtractError(f"Commit 不存在：{commit_hash}") from e

        parent = commit.parents[0] if commit.parents else None

        # la/ld/文件清单/增删行：直接复用 Git Diff 独立计算能力
        diff_result = parse_commit_diff(local_path, commit.hexsha)
        logger.info("特征提取：修改文件数量=%d", diff_result.changed_files)

        code_features = extract_code_features(commit, parent, diff_result)
        logger.info(
            "代码特征提取完成 la=%s ld=%s lt=%s complexity=%s methodCount=%s",
            code_features.la, code_features.ld, code_features.lt,
            code_features.complexity, code_features.method_count,
        )

        behavior_features, scanned = extract_behavior_features(repo, commit, diff_result)
        logger.info(
            "行为特征提取完成（历史扫描 Commit 数=%d）nf=%d nd=%d ns=%d entropy=%s "
            "nuc=%d age=%s ndev=%d exp=%s rexp=%s sexp=%s",
            scanned, behavior_features.nf, behavior_features.nd, behavior_features.ns,
            behavior_features.entropy, behavior_features.nuc, behavior_features.age,
            behavior_features.ndev, behavior_features.exp, behavior_features.rexp,
            behavior_features.sexp,
        )

        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        logger.info("特征提取耗时 commit=%s elapsed=%sms", commit.hexsha, elapsed_ms)

        return FeatureExtractResult(
            commit_id=commit_id,
            commit_hash=commit.hexsha,
            feature_version=feature_version or DEFAULT_FEATURE_VERSION,
            code_features=code_features,
            change_behavior_features=behavior_features,
        )

    except FeatureExtractError:
        raise
    except InvalidGitRepositoryError as e:
        raise FeatureExtractError(f"本地目录不是有效的 Git 仓库：{local_path}") from e
    except GitCommandError as e:
        detail = (e.stderr or e.stdout or str(e)).strip().replace("\n", " ")
        raise FeatureExtractError(f"读取 Git 历史失败：{detail[-300:]}") from e
    except OSError as e:
        raise FeatureExtractError(f"读取本地仓库发生系统错误：{e}") from e
    except Exception as e:  # noqa: BLE001 - 兜底，不允许异常击穿 FastAPI
        logger.exception("feature extract unexpected error commit=%s", commit_hash)
        raise FeatureExtractError(f"特征提取发生未知错误：{e}") from e
    finally:
        if repo is not None:
            repo.close()
