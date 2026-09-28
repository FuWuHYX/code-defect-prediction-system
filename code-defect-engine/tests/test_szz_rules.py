"""SZZ 规则单元测试：Message 识别 / 文件过滤 / 行分类 / 置信度（任务测试项 1-5、7-8、10、14-15）。"""

import pytest

from app.szz.bugfix_rules import classify_message, find_bugfix_keywords
from app.szz.confidence import aggregate_level, evidence_level, meets_min_level
from app.szz.file_rules import classify_source_file
from app.szz.line_rules import (
    classify_deleted_line,
    is_comment_line,
    normalize_ws,
)


# ---------------------------------------------------------------
# 1/2. 关键词识别 + 子串误伤防护
# ---------------------------------------------------------------

@pytest.mark.parametrize("message,expected", [
    ("Fixed crash on login page", ["fixed", "crash"]),
    ("hotfix: repair payment exception", ["hotfix", "repair", "exception"]),
    ("bugfix: resolve issue #123", ["bugfix", "issue"]),
    ("修复空指针异常", ["修复", "异常"]),
    ("correct the defect in parser", ["correct", "defect"]),
])
def test_bugfix_keyword_recognized(message, expected):
    hit = find_bugfix_keywords(message)
    for kw in expected:
        assert kw in hit
    assert classify_message(message).is_candidate is True


@pytest.mark.parametrize("word", ["prefix", "fixture", "suffix", "affix", "fixedwidth"])
def test_fix_substring_false_positive(word):
    # 单词边界：包含 fix 字母片段的普通词不允许命中
    assert find_bugfix_keywords(word) == []
    decision = classify_message(f"rename {word} helper")
    assert decision.is_candidate is False


# ---------------------------------------------------------------
# 3. Merge 排除
# ---------------------------------------------------------------

def test_merge_excluded_by_git_metadata():
    d = classify_message("Merge pull request #2188 from feature/x", is_merge=True)
    assert d.is_candidate is False
    assert d.excluded_reason == "MERGE_COMMIT"


def test_merge_excluded_by_message_without_metadata():
    d = classify_message("Merge branch 'release/2.0' into main")
    assert d.is_candidate is False
    assert d.excluded_reason == "MERGE_COMMIT"


def test_bugfix_keyword_overrides_merge():
    # 明确 bug-fix 关键词可覆盖排除
    d = classify_message("Merge fix for crash in auth module")
    assert d.is_candidate is True
    assert "fix" in d.matched_keywords


# ---------------------------------------------------------------
# 4. docs/refactor/test/ci/format/release 排除
# ---------------------------------------------------------------

@pytest.mark.parametrize("message,reason", [
    ("docs: update README", "DOCS_ONLY"),
    ("documentation refresh", "DOCS_ONLY"),
    ("refactor: split parser into modules", "REFACTOR_ONLY"),
    ("test: add coverage for owner controller", "TEST_ONLY"),
    ("ci: update workflow matrix", "CI_ONLY"),
    ("style: apply google java format", "FORMAT_ONLY"),
    ("bump version to 3.2.0", "RELEASE_ONLY"),
])
def test_exclusion_rules(message, reason):
    d = classify_message(message)
    assert d.is_candidate is False
    assert d.excluded_reason == reason


# ---------------------------------------------------------------
# 5. 正常 bugfix 识别（含排除词共存场景）
# ---------------------------------------------------------------

def test_normal_bugfix_with_docs_context():
    d = classify_message("docs: fix broken anchor in README")
    assert d.is_candidate is True
    assert d.excluded_reason is None
    assert "fix" in d.matched_keywords


def test_chinese_bugfix():
    assert classify_message("修复用户登录崩溃问题").is_candidate is True


# ---------------------------------------------------------------
# 7. whitespace-only 过滤
# ---------------------------------------------------------------

def test_normalize_whitespace():
    assert normalize_ws("\tint  x = 1; ") == normalize_ws("int x=1;")
    assert normalize_ws("a\nb") == "ab"


def test_classify_whitespace_only_line():
    assert classify_deleted_line(
        "    int x = 1;", "A.java", whitespace_only=True
    ) == "WHITESPACE_ONLY"
    assert classify_deleted_line("", "A.java") == "BLANK"
    assert classify_deleted_line("   ", "A.java") == "BLANK"


# ---------------------------------------------------------------
# 8. 注释行识别
# ---------------------------------------------------------------

@pytest.mark.parametrize("content,path,expected", [
    ("// todo fix me", "A.java", True),
    ("/* block comment */", "A.js", True),
    ("* javadoc continuation", "A.cpp", True),
    ("# python comment", "b.py", True),
    ("-- sql comment", "c.sql", True),
    ("<!-- xml comment -->", "pom.xml", True),
    ("int x = 1; // trailing", "A.java", False),
    ("return compute(1);", "A.java", False),
])
def test_comment_line(content, path, expected):
    assert is_comment_line(content, path) is expected
    lt = classify_deleted_line(content, path, whitespace_only=False)
    assert lt == ("COMMENT" if expected else "CODE")


# ---------------------------------------------------------------
# 10. 文件过滤
# ---------------------------------------------------------------

@pytest.mark.parametrize("path,analyze,reason", [
    ("src/main/java/a/A.java", True, None),
    ("scripts/x.py", True, None),
    ("ui/src/C.vue", True, None),
    ("pom.xml", True, None),
    ("build.gradle", True, None),
    ("package-lock.json", False, "LOCK_FILE"),
    ("node_modules/react/index.js", False, "VENDOR_PATH"),
    ("target/classes/a.class", False, "VENDOR_PATH"),
    ("assets/app.min.js", False, "GENERATED_FILE"),
    ("docs/logo.png", False, "BINARY_FILE"),
    ("vendor/lib/helper.go", False, "VENDOR_PATH"),
    ("README.md", False, "NOT_SOURCE"),
    ("dist/bundle.js", False, "VENDOR_PATH"),
    ("src/a.txt", False, "NOT_SOURCE"),
])
def test_file_filter(path, analyze, reason):
    d = classify_source_file(path)
    assert d.analyze is analyze
    assert d.reason == reason


def test_binary_flag_priority():
    d = classify_source_file("src/a.java", is_binary=True)
    assert d.analyze is False and d.reason == "BINARY_FILE"


# ---------------------------------------------------------------
# 14/15. 置信度规则
# ---------------------------------------------------------------

def test_evidence_levels():
    base = dict(line_type="CODE", is_root=False, is_merge=False, large_delete=False)
    assert evidence_level(**base) == "HIGH"
    assert evidence_level(**{**base, "is_root": True}) == "LOW"
    assert evidence_level(**{**base, "is_merge": True}) == "LOW"
    assert evidence_level(**{**base, "line_type": "COMMENT"}) == "LOW"
    assert evidence_level(**{**base, "large_delete": True}) == "LOW"


def test_aggregate_levels():
    # 多信号 HIGH
    assert aggregate_level(["HIGH", "HIGH"], 2, 1, 1) == "HIGH"
    assert aggregate_level(["HIGH"], 1, 2, 1) == "HIGH"
    assert aggregate_level(["HIGH"], 1, 1, 2) == "HIGH"
    # 单信号 MEDIUM
    assert aggregate_level(["HIGH"], 1, 1, 1) == "MEDIUM"
    # 全弱证据 LOW
    assert aggregate_level(["LOW", "LOW"], 2, 1, 1) == "LOW"


def test_min_level_filter():
    assert meets_min_level("HIGH", "MEDIUM")
    assert not meets_min_level("LOW", "MEDIUM")
