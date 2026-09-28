"""Git 仓库同步服务测试。

使用本地 Git 仓库（file 协议）作为“远程源”，不依赖外网：
- 首次 CLONE
- 再次 PULL（源仓库新增提交后 HEAD 更新）
- 错误仓库地址 / 错误分支 / 非 Git 目录 / 路径穿越
- HTTP 接口层失败降级为 code=500 + status=FAILED（不抛 500）
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from git import Repo

from app.core.config import settings
from app.git.git_utils import UnsafeRepositoryPathError
from app.git.repository_service import RepositorySyncError, sync_repository
from main import app

client = TestClient(app)


def _make_commit(repo: Repo, filename: str, content: str, message: str) -> str:
    """在源仓库写入文件并提交，返回新的 commit hash。"""
    path = Path(repo.working_tree_dir) / filename
    path.write_text(content, encoding="utf-8")
    repo.index.add([filename])
    commit = repo.index.commit(message)
    return commit.hexsha


@pytest.fixture
def source_repo(tmp_path):
    """构造一个带初始提交的本地源仓库（main 分支）。"""
    src = tmp_path / "source"
    repo = Repo.init(src)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "tester")
        cw.set_value("user", "email", "tester@example.com")
    head = _make_commit(repo, "README.md", "# demo\n", "initial commit")
    repo.git.branch("-M", "main")
    return src, head


@pytest.fixture(autouse=True)
def isolated_repositories_root(tmp_path, monkeypatch):
    """每个测试使用独立的 repositories 根目录。"""
    root = tmp_path / "repositories"
    monkeypatch.setattr(settings, "REPOSITORIES_DIR", str(root))
    return root


def test_first_sync_clones(source_repo):
    src, head = source_repo

    data = sync_repository(1, str(src), "main", "./repositories/demo")

    assert data.status == "SUCCESS"
    assert data.operation == "CLONE"
    assert data.branch == "main"
    assert data.head_hash == head
    assert data.local_path == "./repositories/demo"
    cloned_file = Path(settings.REPOSITORIES_DIR) / "demo" / "README.md"
    assert cloned_file.read_text(encoding="utf-8") == "# demo\n"


def test_second_sync_pulls_new_commits(source_repo):
    src, first_head = source_repo

    first = sync_repository(1, str(src), "main", "./repositories/demo")
    assert first.operation == "CLONE"

    # 源仓库新增一个提交
    source = Repo(src)
    new_head = _make_commit(source, "main.py", "print('hi')\n", "second commit")

    second = sync_repository(1, str(src), "main", "./repositories/demo")
    assert second.status == "SUCCESS"
    assert second.operation == "PULL"
    assert second.head_hash == new_head
    assert second.head_hash != first_head


def test_invalid_repository_url_raises(tmp_path):
    bad_url = str(tmp_path / "not-exist-repo")

    with pytest.raises(RepositorySyncError):
        sync_repository(2, bad_url, "main", "./repositories/bad-url")


def test_missing_branch_raises(source_repo):
    src, _ = source_repo

    with pytest.raises(RepositorySyncError) as exc:
        sync_repository(3, str(src), "no-such-branch", "./repositories/demo-branch")
    assert "分支" in str(exc.value)


def test_existing_non_git_directory_raises(isolated_repositories_root):
    target = isolated_repositories_root / "fake-repo"
    target.mkdir(parents=True)
    (target / "notes.txt").write_text("not a git repo", encoding="utf-8")

    with pytest.raises(RepositorySyncError) as exc:
        sync_repository(4, "https://example.com/x.git", "main", "./repositories/fake-repo")
    assert "不是有效的 Git 仓库" in str(exc.value)


def test_unsafe_local_path_rejected(source_repo):
    src, _ = source_repo

    with pytest.raises(UnsafeRepositoryPathError):
        sync_repository(5, str(src), "main", "../../../etc/passwd")


def test_api_failure_returns_failed_payload(tmp_path):
    """接口层：同步失败必须返回 code=500/status=FAILED，而不是 500 崩溃。"""
    resp = client.post(
        "/api/engine/repository/sync",
        json={
            "projectId": 99,
            "repositoryUrl": str(tmp_path / "not-exist-repo"),
            "branch": "main",
            "localPath": "./repositories/api-fail",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 500
    assert body["message"] == "repository sync failed"
    assert body["data"]["status"] == "FAILED"
    assert body["data"]["error"]


def test_api_success_camel_case_contract(source_repo):
    src, head = source_repo

    resp = client.post(
        "/api/engine/repository/sync",
        json={
            "projectId": 7,
            "repositoryUrl": str(src),
            "branch": "main",
            "localPath": "./repositories/api-ok",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["status"] == "SUCCESS"
    assert data["operation"] == "CLONE"
    assert data["headHash"] == head
    assert data["localPath"] == "./repositories/api-ok"

