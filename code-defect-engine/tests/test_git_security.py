"""Git 安全加固测试（协议白名单 / 分支校验 / 超时归因）。

覆盖：
- repositoryUrl 仅允许 http:// https://；拒绝 file:// ssh:// git:// ftp://
  UNC 路径与本机绝对路径，并返回可枚举错误码 INVALID_REPOSITORY_URL；
- branch 格式校验：拒绝空、控制字符、路径穿越、空格等非法输入（INVALID_BRANCH），
  合法的 main / master / develop / feature/xxx / release/x.y 放行；
- clone 超时（GitCommandError 超时特征）→ GIT_TIMEOUT，且 clone 确实传入了
  kill_after_timeout，保证不会无限挂起；
- 接口层把错误码透传给调用方，不抛 500 崩溃。

注意：tests/conftest.py 为兼容既有离线测试默认放行本地路径
（ALLOW_LOCAL_REPO_URLS=True），本文件用 autouse fixture 还原生产策略。
"""

import subprocess

import pytest
from fastapi.testclient import TestClient
from git import GitCommandError, Repo

from app.core.config import settings
from app.git import repository_service
from app.git.repository_service import (
    GitTimeoutError,
    InvalidBranchError,
    InvalidRepositoryUrlError,
    RepositorySyncError,
    _is_timeout_error,
    _validate_branch,
    sync_repository,
)
from main import app

client = TestClient(app)

REMOTE_URL = "https://github.com/example/demo.git"


@pytest.fixture(autouse=True)
def production_environment(tmp_path, monkeypatch):
    """还原生产策略：禁止本地路径仓库；仓库落盘到临时目录。"""
    monkeypatch.setattr(settings, "ALLOW_LOCAL_REPO_URLS", False)
    monkeypatch.setattr(settings, "REPOSITORIES_DIR", str(tmp_path / "repositories"))


# ---------------------------------------------------------------------
# 仓库地址协议白名单
# ---------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "file:///tmp/demo.git",
    "file://C:/repos/demo",
    "ssh://git@github.com/example/demo.git",
    "git://github.com/example/demo.git",
    "ftp://example.com/demo.git",
    "/etc/passwd",
    "/home/git/demo.git",
    r"C:\repos\demo",
    r"\\server\share\demo.git",
])
def test_dangerous_repository_url_rejected(url):
    with pytest.raises(InvalidRepositoryUrlError) as exc:
        sync_repository(1, url, "main", "./repositories/unsafe")

    assert exc.value.error_code == "INVALID_REPOSITORY_URL"


@pytest.mark.parametrize("url", ["", "   ", "https://", "http://"])
def test_empty_or_hostless_repository_url_rejected(url):
    with pytest.raises(InvalidRepositoryUrlError):
        sync_repository(1, url, "main", "./repositories/empty")


def test_optional_host_whitelist(monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_REPO_HOSTS", ["github.com"])

    with pytest.raises(InvalidRepositoryUrlError) as exc:
        sync_repository(1, "https://gitee.com/example/demo.git", "main",
                        "./repositories/host")
    assert exc.value.error_code == "INVALID_REPOSITORY_URL"


# ---------------------------------------------------------------------
# 分支名校验
# ---------------------------------------------------------------------

@pytest.mark.parametrize("branch", [
    "",
    "   ",
    "main\x00",
    "feature/../etc/passwd",
    "bad branch",
    "release/",
    "main..dev",
    "main//dev",
    "abc@{0}",
    "x" * 300,
])
def test_invalid_branch_rejected(branch):
    with pytest.raises(InvalidBranchError) as exc:
        sync_repository(1, REMOTE_URL, branch, "./repositories/branch")

    assert exc.value.error_code == "INVALID_BRANCH"


@pytest.mark.parametrize("branch", [
    "main", "master", "develop", "feature/xxx", "release/1.2", "fix-1_hot",
])
def test_valid_branch_accepted(branch):
    assert _validate_branch(branch) == branch


# ---------------------------------------------------------------------
# 超时
# ---------------------------------------------------------------------

def test_timeout_hint_detection():
    assert _is_timeout_error("fatal: Clone timed out after 300 seconds")
    assert _is_timeout_error("operation exceeded timeout")
    assert not _is_timeout_error("remote: Repository not found")


def test_clone_timeout_uses_subprocess_hard_timeout(monkeypatch):
    """Windows 等不支持 kill_after_timeout 的平台：subprocess 硬超时 → GIT_TIMEOUT。"""
    monkeypatch.setattr(repository_service, "_SUPPORTS_KILL_AFTER_TIMEOUT", False)
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured.update(kwargs)
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(repository_service.subprocess, "run", fake_run)

    with pytest.raises(GitTimeoutError) as exc:
        sync_repository(1, REMOTE_URL, "main", "./repositories/timeout")

    assert exc.value.error_code == "GIT_TIMEOUT"
    assert captured["timeout"] == settings.GIT_TIMEOUT
    assert captured["cmd"][0] == "git"
    # 必须以参数列表调用，禁用 shell，杜绝命令注入
    assert "shell" not in captured


def test_clone_timeout_via_kill_after_timeout(monkeypatch):
    """支持 kill_after_timeout 的平台：GitPython 超时错误 → GIT_TIMEOUT。"""
    monkeypatch.setattr(repository_service, "_SUPPORTS_KILL_AFTER_TIMEOUT", True)
    captured = {}

    def fake_clone(repository_url, target_dir, **kwargs):
        captured.update(kwargs)
        raise GitCommandError(
            ["git", "clone"], 1,
            stderr="Git command exceeded timeout of %s seconds"
                   % settings.GIT_TIMEOUT,
        )

    monkeypatch.setattr(Repo, "clone_from", fake_clone)

    with pytest.raises(GitTimeoutError) as exc:
        sync_repository(1, REMOTE_URL, "main", "./repositories/timeout")

    assert exc.value.error_code == "GIT_TIMEOUT"
    assert captured.get("kill_after_timeout") == settings.GIT_TIMEOUT


def test_pull_timeout_uses_subprocess_hard_timeout(tmp_path, monkeypatch):
    """已存在仓库的 fetch 超时 → GIT_TIMEOUT，且同样施加硬超时。"""
    monkeypatch.setattr(repository_service, "_SUPPORTS_KILL_AFTER_TIMEOUT", False)
    target = tmp_path / "repositories" / "existing"
    target.mkdir(parents=True)
    repo = Repo.init(target)
    repo.create_remote("origin", REMOTE_URL)

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured.update(kwargs)
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(repository_service.subprocess, "run", fake_run)

    with pytest.raises(GitTimeoutError) as exc:
        sync_repository(1, REMOTE_URL, "main", "./repositories/existing")

    assert exc.value.error_code == "GIT_TIMEOUT"
    assert captured["cmd"][1] == "fetch"
    assert captured["timeout"] == settings.GIT_TIMEOUT


def test_subprocess_git_failure_is_classified(monkeypatch):
    """subprocess 下 git 返回非 0：转成 GitCommandError 并沿用既有错误归类。"""
    monkeypatch.setattr(repository_service, "_SUPPORTS_KILL_AFTER_TIMEOUT", False)

    def fake_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            128, cmd, stderr="fatal: couldn't find remote ref no-such-branch")

    monkeypatch.setattr(repository_service.subprocess, "run", fake_run)

    with pytest.raises(RepositorySyncError) as exc:
        sync_repository(1, REMOTE_URL, "main", "./repositories/failed")

    assert exc.value.error_code == "GIT_SYNC_FAILED"
    assert "分支" in str(exc.value)


# ---------------------------------------------------------------------
# 接口层错误码透传
# ---------------------------------------------------------------------

def test_api_returns_invalid_repository_url_error_code():
    resp = client.post(
        "/api/engine/repository/sync",
        json={
            "projectId": 1,
            "repositoryUrl": "ssh://git@github.com/example/demo.git",
            "branch": "main",
            "localPath": "./repositories/ssh",
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["errorCode"] == "INVALID_REPOSITORY_URL"
    assert body["data"]["status"] == "FAILED"


def test_api_returns_invalid_branch_error_code():
    resp = client.post(
        "/api/engine/repository/sync",
        json={
            "projectId": 1,
            "repositoryUrl": REMOTE_URL,
            "branch": "feature/../etc",
            "localPath": "./repositories/branch",
        },
    )

    assert resp.status_code == 200
    assert resp.json()["errorCode"] == "INVALID_BRANCH"
