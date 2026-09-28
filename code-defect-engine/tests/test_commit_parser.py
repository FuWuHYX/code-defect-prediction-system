"""Commit 历史解析服务测试。

使用本地 Git 仓库（含主线提交 + 一次 Merge）验证：
- 按时间倒序读取、limit 生效、字段完整
- Merge Commit 不跳过且 parent_hash 只取第一父提交
- 重复解析结果稳定
- 空仓库返回 total=0 不报错
- 无效路径 / 不存在分支 / 路径穿越 明确报错
- HTTP 接口层失败降级为 code=500（不崩溃）
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from git import Repo

from app.core.config import settings
from app.git.commit_parser import CommitParseError, parse_commits
from app.git.git_utils import UnsafeRepositoryPathError
from main import app

client = TestClient(app)


def _commit_file(repo: Repo, filename: str, content: str, message: str) -> str:
    path = Path(repo.working_tree_dir) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    repo.index.add([str(path.relative_to(Path(repo.working_tree_dir)))])
    return repo.index.commit(message).hexsha


def _configure_user(repo: Repo) -> None:
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "tester")
        cw.set_value("user", "email", "tester@example.com")


@pytest.fixture
def history_repo(tmp_path):
    """构造 main 上三个提交 + 一个分支合并（产生 Merge Commit）的仓库。"""
    src = tmp_path / "source"
    repo = Repo.init(src)
    _configure_user(repo)
    repo.git.branch("-M", "main")
    h1 = _commit_file(repo, "a.txt", "a1\n", "first commit")
    h2 = _commit_file(repo, "b.txt", "b1\n", "second commit")

    # 从 h1 切出分支并追加一个提交，再合回 main（生成 merge commit）
    repo.git.checkout("-b", "feature", h1)
    hf = _commit_file(repo, "f.txt", "f1\n", "feature commit")
    repo.git.checkout("main")
    repo.git.merge("feature", "--no-ff", "-m", "merge feature branch")
    merge_hash = repo.head.commit.hexsha

    all_hashes = {merge_hash, h2, hf, h1}
    return src, merge_hash, all_hashes


@pytest.fixture(autouse=True)
def isolated_repositories_root(tmp_path, monkeypatch):
    root = tmp_path / "repositories"
    monkeypatch.setattr(settings, "REPOSITORIES_DIR", str(root))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _clone_to_repositories(src, name: str) -> None:
    Repo.clone_from(str(src), Path(settings.REPOSITORIES_DIR) / name, branch="main")


def test_parse_commits_reverse_order_and_fields(history_repo):
    src, merge_hash, all_hashes = history_repo
    _clone_to_repositories(src, "demo")

    result = parse_commits(1, "./repositories/demo", "main", 500)

    assert result.total == 4
    hashes = [c.commit_hash for c in result.commits]
    # 最新 merge 在最前，整体时间倒序；四条提交全部读到
    assert hashes[0] == merge_hash
    assert set(hashes) == all_hashes

    first = result.commits[0]
    assert first.short_hash == first.commit_hash[:7]
    assert first.author_name == "tester"
    assert first.author_email == "tester@example.com"
    assert first.committer_name == "tester"
    assert first.commit_message.startswith("merge feature branch")
    # yyyy-MM-dd'T'HH:mm:ss
    assert len(first.commit_time) == 19 and "T" in first.commit_time


def test_merge_commit_keeps_first_parent_only(history_repo):
    src, _, _ = history_repo
    _clone_to_repositories(src, "demo")

    result = parse_commits(1, "./repositories/demo", "main", 500)
    merge_commit = result.commits[0]
    local_repo = Repo(Path(settings.REPOSITORIES_DIR) / "demo")
    merge_obj = local_repo.commit(merge_commit.commit_hash)

    assert len(merge_obj.parents) == 2
    # 统一策略：只记录第一父提交（main 主线父）
    assert merge_commit.parent_hash == merge_obj.parents[0].hexsha


def test_root_commit_parent_is_null(history_repo):
    src, _, _ = history_repo
    _clone_to_repositories(src, "demo")

    result = parse_commits(1, "./repositories/demo", "main", 500)
    root = result.commits[-1]
    assert root.parent_hash is None


def test_limit_respected(history_repo):
    src, merge_hash, _ = history_repo
    _clone_to_repositories(src, "demo")

    result = parse_commits(1, "./repositories/demo", "main", 2)
    assert result.total == 2
    assert result.commits[0].commit_hash == merge_hash


def test_reparse_is_stable(history_repo):
    src, _, _ = history_repo
    _clone_to_repositories(src, "demo")

    first = parse_commits(1, "./repositories/demo", "main", 500)
    second = parse_commits(1, "./repositories/demo", "main", 500)
    assert [c.commit_hash for c in first.commits] == [c.commit_hash for c in second.commits]
    assert len(first.commits) == len(second.commits)


def test_empty_repository_returns_zero(tmp_path):
    empty_dir = Path(settings.REPOSITORIES_DIR) / "empty"
    repo = Repo.init(empty_dir)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "tester")
        cw.set_value("user", "email", "t@example.com")
    repo.git.branch("-M", "main")

    result = parse_commits(2, "./repositories/empty", "main", 500)
    assert result.total == 0
    assert result.commits == []


def test_invalid_local_path_raises():
    with pytest.raises(CommitParseError):
        parse_commits(3, "./repositories/not-cloned", "main", 500)


def test_path_traversal_rejected(history_repo):
    src, _, _ = history_repo
    with pytest.raises(UnsafeRepositoryPathError):
        parse_commits(4, "../../../etc/passwd", "main", 500)


def test_missing_branch_raises(history_repo):
    src, _, _ = history_repo
    _clone_to_repositories(src, "demo")

    with pytest.raises(CommitParseError) as exc:
        parse_commits(5, "./repositories/demo", "no-such-branch", 500)
    assert "分支" in str(exc.value)


def test_api_success_contract(history_repo):
    src, merge_hash, _ = history_repo
    _clone_to_repositories(src, "api-ok")

    resp = client.post(
        "/api/engine/commits/parse",
        json={
            "projectId": 7,
            "localPath": "./repositories/api-ok",
            "branch": "main",
            "limit": 500,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["total"] == 4
    assert body["data"]["commits"][0]["commitHash"] == merge_hash
    assert "parentHash" in body["data"]["commits"][0]


def test_api_failure_returns_code_500():
    resp = client.post(
        "/api/engine/commits/parse",
        json={
            "projectId": 8,
            "localPath": "./repositories/missing-api",
            "branch": "main",
            "limit": 100,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 500
    assert "commit parse failed" in body["message"]
    assert body["data"]["total"] == 0
    assert body["data"]["commits"] == []
