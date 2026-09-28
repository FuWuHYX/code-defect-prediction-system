"""微调文本构建器单元测试（纯 CPU，无外部依赖）。"""

from app.finetune.text_builder import (
    FileDiffLike,
    build_commit_text,
    is_binary_path,
    is_excluded_path,
    split_patch_lines,
)


def _patch(changed_prefix="", context_prefix=""):
    return (
        "diff --git a/src/A.java b/src/A.java\n"
        "index 1111111..2222222 100644\n"
        "--- a/src/A.java\n"
        "+++ b/src/A.java\n"
        "@@ -10,4 +10,5 @@\n"
        f" {context_prefix}context line one\n"
        f"-{changed_prefix}removed old line\n"
        f"+{changed_prefix}added new line\n"
        " context line two\n"
    )


def test_template_contains_markers_and_content():
    built = build_commit_text("fix login bug", [FileDiffLike("src/A.java", "MODIFY", _patch())])
    text = built.text
    assert "[COMMIT]" in text
    assert "fix login bug" in text
    assert "[FILE]" in text and "[DIFF]" in text
    assert "src/A.java" in text
    # 变更方向保留
    assert "-removed old line" in text
    assert "+added new line" in text
    # 上下文行保留
    assert "context line one" in text and "context line two" in text


def test_patch_metadata_stripped():
    built = build_commit_text("msg", [FileDiffLike("src/A.java", "MODIFY", _patch())])
    for forbidden in ("diff --git", "index 1111111", "@@ -10", "--- a/", "+++ b/"):
        assert forbidden not in built.text


def test_split_patch_lines_direction_and_context():
    changed, context = split_patch_lines(_patch())
    assert changed == ["-removed old line", "+added new line"]
    assert context == [" context line one", " context line two"]


def test_empty_message_omits_commit_section():
    built = build_commit_text("", [FileDiffLike("src/A.java", "MODIFY", _patch())])
    assert "[COMMIT]" not in built.text
    assert "[FILE]" in built.text
    assert built.text.strip()


def test_none_message_omits_commit_section():
    built = build_commit_text(None, [FileDiffLike("src/A.java", "MODIFY", _patch())])
    assert "[COMMIT]" not in built.text


def test_binary_and_artifact_exclusion():
    files = [
        FileDiffLike("assets/logo.png", "ADD", "binary stuff"),
        FileDiffLike("lib/foo.jar", "ADD", "PK.."),
        FileDiffLike("node_modules/x.js", "MODIFY", "+a"),
        FileDiffLike("target/Main.class", "ADD", "\xca\xfe"),
    ]
    built = build_commit_text("msg", files)
    assert built.skipped_binary >= 2
    assert built.skipped_path >= 2
    assert "logo.png" not in built.text
    assert "node_modules" not in built.text and "target" not in built.text


def test_none_diff_text_treated_as_binary():
    built = build_commit_text("msg", [FileDiffLike("img.png", "ADD", None)])
    assert built.skipped_binary == 1
    assert built.used_files == 0


def test_truncation_prefers_changed_lines_over_context():
    # 20 条改动行（高优先级）+ 20 条上下文行；预算只够放改动行
    lines = (
        "@@ -1 +1 @@\n"
        + "".join(f"+CHANGE_{i:02d}_xxxxxxxxxxxxxxxxxxxxxx\n" for i in range(20))
        + "".join(f" CTX_{i:02d}_yyyyyyyyyyyyyyyyyyyyyy\n" for i in range(20))
    )
    built = build_commit_text(
        "m", [FileDiffLike("src/Big.java", "MODIFY", lines)], max_chars=400
    )
    assert built.truncated is True
    assert "CHANGE_00" in built.text
    # 预算被改动行占满，上下文应全部被丢弃
    assert "CTX_00" not in built.text


def test_path_helpers():
    assert is_binary_path("a/b.PNG")
    assert is_binary_path("app.jar")
    assert is_excluded_path("x/node_modules/y.js")
    assert is_excluded_path("target/classes/C.class")
    assert not is_excluded_path("src/main/java/App.java")
