"""Commit 语义文本构建测试（不依赖网络 / CodeBERT，仅用本地临时 Git 仓库）。

覆盖：
    1. 文本包含 message / 文件路径 / 有效 +/- 代码行
    2. diff --git / index / +++ / --- / @@ 等元信息被剥离
    3. 二进制文件不进入代码段
    4. 根提交（无父提交，与空树对比）正常
    5. 超长 Diff 被截断且不崩溃
    6. 非法仓库路径 / 非法 Commit Hash 返回分类中文错误
"""

from pathlib import Path

import pytest
from git import Repo

from app.core.config import settings
from app.semantic.commit_text_builder import (
    SemanticTextError,
    build_commit_text,
)


@pytest.fixture(autouse=True)
def isolated_repositories_root(tmp_path, monkeypatch):
    root = tmp_path / "repositories"
    monkeypatch.setattr(settings, "REPOSITORIES_DIR", str(root))
    return root


def _init_repo(path: Path) -> Repo:
    repo = Repo.init(path)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "tester")
        cw.set_value("user", "email", "tester@example.com")
    repo.git.checkout("-b", "main")
    return repo


def _commit(repo: Repo, filename: str, content: str, message: str) -> str:
    path = Path(repo.working_tree_dir) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    repo.index.add([filename])
    return repo.index.commit(message).hexsha


def test_text_contains_message_paths_and_code(tmp_path):
    repo_dir = tmp_path / "repositories" / "demo"
    repo = _init_repo(repo_dir)
    _commit(repo, "src/a.py", "print('hello')\n", "initial")
    h = _commit(
        repo, "src/a.py",
        "print('hello')\nprint('world')\n",
        "fix: add world output",
    )
    repo.close()

    result = build_commit_text("./repositories/demo", h)

    assert "fix: add world output" in result.text
    assert "src/a.py" in result.text
    assert "+print('world')" in result.text
    assert result.changed_files == 1
    assert result.binary_files == 0
    assert result.truncated is False
    # 无 Git 元信息噪音
    assert "diff --git" not in result.text
    assert "+++ " not in result.text
    assert "--- " not in result.text
    assert "@@" not in result.text
    assert "\nindex " not in result.text


def test_binary_file_not_in_code(tmp_path):
    repo_dir = tmp_path / "repositories" / "bindemo"
    repo = _init_repo(repo_dir)
    _commit(repo, "README.md", "# hi\n", "init")
    png = Path(repo.working_tree_dir) / "assets" / "logo.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    png.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00binary-bytes")
    repo.index.add(["assets/logo.png"])
    h = repo.index.commit("add binary logo").hexsha
    repo.close()

    result = build_commit_text("./repositories/bindemo", h)

    assert result.binary_files == 1
    assert result.changed_files == 1
    # 路径保留，但二进制内容 / Binary files 标记不进入模型文本
    assert "assets/logo.png" in result.text
    assert "Binary files" not in result.text
    assert "code changes:" not in result.text


def test_root_commit_compared_with_empty_tree(tmp_path):
    repo_dir = tmp_path / "repositories" / "rootdemo"
    repo = _init_repo(repo_dir)
    h = _commit(repo, "src/main.py", "def main():\n    return 1\n", "initial import")
    repo.close()

    result = build_commit_text("./repositories/rootdemo", h)

    assert "initial import" in result.text
    assert "+def main():" in result.text
    assert result.truncated is False


def test_overlong_diff_is_truncated_and_safe(tmp_path):
    repo_dir = tmp_path / "repositories" / "longdemo"
    repo = _init_repo(repo_dir)
    _commit(repo, "big.py", "x = 1\n", "init")
    huge = "\n".join(f"line_{i} = {i}" for i in range(50000))
    h = _commit(repo, "big.py", huge + "\n", "feat: huge change")
    repo.close()

    result = build_commit_text("./repositories/longdemo", h, code_max_chars=2048)

    assert result.truncated is True
    assert result.text_chars <= 3500
    assert "truncated" in result.text


def test_invalid_repo_raises_chinese_error(tmp_path):
    with pytest.raises(SemanticTextError) as exc:
        build_commit_text("./repositories/not-exist", "a" * 40)
    assert "仓库" in str(exc.value)


def test_path_traversal_rejected(tmp_path):
    with pytest.raises(SemanticTextError):
        build_commit_text("./repositories/../secret", "a" * 40)


def test_invalid_commit_hash_raises(tmp_path):
    repo_dir = tmp_path / "repositories" / "demo2"
    repo = _init_repo(repo_dir)
    _commit(repo, "README.md", "x\n", "init")
    repo.close()

    with pytest.raises(SemanticTextError) as exc:
        build_commit_text("./repositories/demo2", "deadbeef" * 5)
    assert "Commit 不存在" in str(exc.value)
