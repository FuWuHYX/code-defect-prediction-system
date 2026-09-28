"""Git Commit Diff 解析服务测试。

在本地构造覆盖各类变更的提交链：
根提交 ADD → 修改文件 → 追加文件内容 → 新增文件 → 重命名 → 二进制文件 → 删除文件，
验证 changeType、行数统计（排除 +++/---/@@）、首提交空树对比、
二进制文件不产生文本 diff、坏路径 / 坏 Commit 报错，以及 HTTP 层降级。
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from git import Repo

from app.core.config import settings
from app.git.diff_parser import DiffParseError, parse_commit_diff
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_repositories_root(tmp_path, monkeypatch):
    root = tmp_path / "repositories"
    monkeypatch.setattr(settings, "REPOSITORIES_DIR", str(root))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _configure_user(repo: Repo) -> None:
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "tester")
        cw.set_value("user", "email", "tester@example.com")


def _write(repo_dir: Path, rel: str, content: str) -> None:
    path = repo_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _add_commit(repo: Repo, paths: list[str], message: str) -> str:
    repo.index.add(paths)
    return repo.index.commit(message).hexsha


def _by_name(result, name: str):
    matches = [f for f in result.files if f.file_name == name]
    assert len(matches) == 1, f"expect exactly one {name}, got {[f.file_name for f in result.files]}"
    return matches[0]


@pytest.fixture
def scenario_repo(tmp_path, isolated_repositories_root):
    """构造完整变更链的源仓库并克隆到 repositories/scene。"""
    src = tmp_path / "source"
    repo = Repo.init(src)
    _configure_user(repo)
    repo.git.branch("-M", "main")

    # 1) 根提交：新增两个文本文件（与空树比较，不得报错）
    _write(src, "README.md", "r1\nr2\nr3\n")
    _write(src, "src/app.py", "print('a')\nprint('b')\n")
    root_hash = _add_commit(repo, ["README.md", "src/app.py"], "initial commit")

    # 2) 修改 app.py：第 1 行替换 +1 -1
    _write(src, "src/app.py", "print('changed')\nprint('b')\n")
    modify_hash = _add_commit(repo, ["src/app.py"], "modify app")

    # 3) 追加两行 +2 -0
    _write(src, "src/app.py", "print('changed')\nprint('b')\nprint('c')\nprint('d')\n")
    append_hash = _add_commit(repo, ["src/app.py"], "append app")

    # 4) 新增文件 +4
    _write(src, "src/util.py", "def a():\n    return 1\n\n# end\n")
    add_hash = _add_commit(repo, ["src/util.py"], "add util")

    # 5) 纯重命名（100% 相似），git mv 会自动暂存删除+新增
    repo.git.mv("src/util.py", "src/helper.py")
    rename_hash = repo.index.commit("rename util").hexsha

    # 6) 新增二进制文件（PNNUL 字节，Git 必识别为二进制）
    binary_path = src / "assets" / "logo.png"
    binary_path.parent.mkdir(parents=True, exist_ok=True)
    binary_path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\xffbinarydata")
    binary_hash = _add_commit(repo, ["assets/logo.png"], "add binary")

    # 7) 删除 README.md
    (src / "README.md").unlink()
    repo.index.remove(["README.md"])
    delete_hash = repo.index.commit("delete readme").hexsha

    Repo.clone_from(str(src), Path(settings.REPOSITORIES_DIR) / "scene", branch="main")

    return {
        "root": root_hash,
        "modify": modify_hash,
        "append": append_hash,
        "add": add_hash,
        "rename": rename_hash,
        "binary": binary_hash,
        "delete": delete_hash,
    }


def test_root_commit_against_empty_tree(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["root"])
    assert result.changed_files == 2
    assert result.added_lines == 5  # 3 + 2
    assert result.deleted_lines == 0

    readme = _by_name(result, "README.md")
    assert readme.change_type == "ADD"
    assert readme.old_file_path is None
    assert readme.new_file_path == "README.md"
    assert readme.file_extension == "md"
    assert readme.added_lines == 3
    assert "+++ b/README.md" in readme.diff_text
    # +++/--- 文件头不允许被计入增删行
    assert readme.deleted_lines == 0

    app = _by_name(result, "app.py")
    assert app.change_type == "ADD"
    assert app.file_extension == "py"


def test_modify_exact_one_plus_one_minus(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["modify"])
    assert result.changed_files == 1
    app = _by_name(result, "app.py")
    assert app.change_type == "MODIFY"
    assert app.old_file_path == "src/app.py"
    assert app.new_file_path == "src/app.py"
    assert app.added_lines == 1
    assert app.deleted_lines == 1
    # 块头不应出现在行数统计中
    assert "@@" in app.diff_text


def test_append_only_additions(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["append"])
    app = _by_name(result, "app.py")
    assert app.change_type == "MODIFY"
    assert app.added_lines == 2
    assert app.deleted_lines == 0
    assert result.added_lines == 2


def test_add_new_file(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["add"])
    util = _by_name(result, "util.py")
    assert util.change_type == "ADD"
    assert util.old_file_path is None
    assert util.new_file_path == "src/util.py"
    assert util.added_lines == 4
    assert util.deleted_lines == 0


def test_rename_detected(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["rename"])
    assert result.changed_files == 1
    f = result.files[0]
    assert f.change_type == "RENAME"
    assert f.old_file_path == "src/util.py"
    assert f.new_file_path == "src/helper.py"
    assert f.file_name == "helper.py"
    # 纯重命名无内容增删
    assert f.added_lines == 0
    assert f.deleted_lines == 0


def test_binary_file_no_text_diff(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["binary"])
    assert result.changed_files == 1
    logo = _by_name(result, "logo.png")
    assert logo.change_type == "ADD"
    assert logo.file_extension == "png"
    assert logo.diff_text is None
    assert logo.added_lines == 0
    assert logo.deleted_lines == 0


def test_delete_file(scenario_repo):
    result = parse_commit_diff("./repositories/scene", scenario_repo["delete"])
    assert result.changed_files == 1
    readme = _by_name(result, "README.md")
    assert readme.change_type == "DELETE"
    assert readme.old_file_path == "README.md"
    assert readme.new_file_path is None
    assert readme.added_lines == 0
    assert readme.deleted_lines == 3


def test_invalid_local_path_raises(scenario_repo):
    with pytest.raises(DiffParseError):
        parse_commit_diff("./repositories/missing-dir", scenario_repo["modify"])


def test_invalid_commit_hash_raises(scenario_repo):
    with pytest.raises(DiffParseError) as exc:
        parse_commit_diff("./repositories/scene", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    assert "Commit" in str(exc.value)


def test_api_success_contract(scenario_repo):
    resp = client.post(
        "/api/engine/commits/diff",
        json={"localPath": "./repositories/scene", "commitHash": scenario_repo["modify"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["changedFiles"] == 1
    assert data["addedLines"] == 1
    assert data["deletedLines"] == 1
    assert data["files"][0]["changeType"] == "MODIFY"
    assert "diffText" in data["files"][0]


def test_api_failure_returns_code_500(scenario_repo):
    resp = client.post(
        "/api/engine/commits/diff",
        json={"localPath": "./repositories/no-such", "commitHash": scenario_repo["modify"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 500
    assert "commit diff failed" in body["message"]
    assert body["data"]["changedFiles"] == 0
