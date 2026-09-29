"""SZZ Git 端到端测试：在临时目录构建真实 Git 历史验证 blame / rename / 过滤 /
聚合 / 缓存 / 错误隔离 / 导出文件（任务测试项 6-13、16-23）。

历史（时间严格递增，避免同秒被未来时间过滤误杀）：
    root     2020-01-01  Main.java(含 buggy 行) / Deprecated.java /
                        logo.png(二进制) / util.py
    feature  2020-01-03  Service.java(注释+3 buggy 行) /
                        util.py 增加 parse_int / net/Client.java
    fix1     2020-01-05  修复 Service 3 行代码+1 行注释、Main 的 root buggy 行
    fix2     2020-01-07  删除 util.py 中 parse_int 旧行（feature 引入）
    fix3     2020-01-09  RENAME net/Client.java -> ApiClient.java 并删旧行
    fix4     2020-01-11  纯空白行 + 删二进制 + 整文件删除（应全部跳过）
    bogus    不存在的 hash（验证单 commit 失败不中断整批）
"""

import csv
import os
from datetime import datetime

import pytest
from git import Repo

from app.szz import pipeline as pl
from app.szz.exporter import export_all
from app.szz.git_szz import (
    BlameRecord,
    blame_parent_file,
    get_fix_file_changes,
)
from app.szz.szz_cache import SzzCache


# ---------------------------------------------------------------
# 临时真实仓库夹具
# ---------------------------------------------------------------

def _write(repo_dir, rel, content):
    path = repo_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if content is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(content)


def _commit(repo_dir, rel_writes, message, when):
    repo = Repo(repo_dir)
    deletions = []
    for rel, content in rel_writes.items():
        if content is None:
            deletions.append(rel)
        else:
            _write(repo_dir, rel, content)
    if deletions:
        repo.index.remove(deletions)
    repo.index.add([rel for rel in rel_writes if rel not in deletions])
    return repo.index.commit(
        message,
        author_date=f"{when}T10:00:00",
        commit_date=f"{when}T10:00:00",
    )


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    repo_dir = tmp_path_factory.mktemp("szz_repo")
    repo = Repo.init(repo_dir)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "SZZ Test")
        cw.set_value("user", "email", "szz@test.local")

    root = _commit(repo_dir, {
        "src/Main.java": b"public class Main {\n"
                         b"    int value = 1;\n"
                         b"    int run() {\n"
                         b"        return null; // buggy line\n"
                         b"    }\n"
                         b"}\n",
        "src/Deprecated.java": b"public class Deprecated {\n"
                               b"    void old() {\n"
                               b"        System.out.println(\"old\");\n"
                               b"    }\n"
                               b"}\n",
        "img/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00binary-bytes",
        "lib/util.py": b"def helper():\n    x = 1\n    return x\n",
    }, "initial import", "2020-01-01")

    _commit(repo_dir, {
        "src/service/Service.java": b"public class Service {\n"
                                    b"    // TODO validate input\n"
                                    b"    public String save(String input) {\n"
                                    b"        String s = null;\n"
                                    b"        s.trim();\n"
                                    b"        System.out.println(s);\n"
                                    b"        return s;\n"
                                    b"    }\n"
                                    b"}\n",
        "lib/util.py": b"def helper():\n    x = 1\n    return x\n\n\n"
                       b"def parse_int(v):\n    return int(v)\n",
        "net/Client.java": b"class Client {\n"
                           b"    String host = \"localhost\";\n"
                           b"    int port = 80;\n"
                           b"    int timeout = 30;\n"
                           b"}\n",
    }, "feature: save service and helpers", "2020-01-03")

    fix1 = _commit(repo_dir, {
        "src/service/Service.java": b"public class Service {\n"
                                    b"    public String save(String input) {\n"
                                    b"        String s = input == null ? \"\" : input;\n"
                                    b"        return s;\n"
                                    b"    }\n"
                                    b"}\n",
        "src/Main.java": b"public class Main {\n"
                         b"    int value = 1;\n"
                         b"    int run() {\n"
                         b"        return 0;\n"
                         b"    }\n"
                         b"}\n",
    }, "fix: repair save crash and null defect", "2020-01-05")

    fix2 = _commit(repo_dir, {
        "lib/util.py": b"def helper():\n    x = 1\n    return x\n\n\n"
                       b"def parse_int(v, default=0):\n"
                       b"    try:\n        return int(v)\n"
                       b"    except (TypeError, ValueError):\n"
                       b"        return default\n",
    }, "hotfix: parser error on bad input", "2020-01-07")

    # 重命名必须在工作区先落新文件、删旧文件（保留足够相似度以触发 rename 检测）
    _write(repo_dir, "net/ApiClient.java",
           b"class Client {\n"
           b"    String host = \"localhost\";\n"
           b"    int timeout = 30;\n"
           b"}\n")
    (repo_dir / "net" / "Client.java").unlink()
    repo.index.add(["net/ApiClient.java"])
    repo.index.remove(["net/Client.java"])
    fix3 = repo.index.commit(
        "fix client port bug",
        author_date="2020-01-09T10:00:00",
        commit_date="2020-01-09T10:00:00",
    )

    fix4 = _commit(repo_dir, {
        "src/Main.java": b"public class Main {\n"
                         b"\tint value = 1;\n"
                         b"    int run() {\n"
                         b"        return 0;\n"
                         b"    }\n"
                         b"}\n",
        "img/logo.png": None,
        "src/Deprecated.java": None,
    }, "fix formatting and remove broken assets", "2020-01-11")

    repo.close()

    commits = [
        ("root", root, "initial import"),
        ("fix1", fix1, "fix: repair save crash and null defect"),
        ("fix2", fix2, "hotfix: parser error on bad input"),
        ("fix3", fix3, "fix client port bug"),
        ("fix4", fix4, "fix formatting and remove broken assets"),
    ]
    return {"dir": repo_dir, "commits": commits,
            "root_sha": root.hexsha,
            "fix1": fix1.hexsha, "fix2": fix2.hexsha,
            "fix3": fix3.hexsha, "fix4": fix4.hexsha}


def _db_rows(history):
    times = {
        history["root_sha"]: "2020-01-01 10:00:00",
        history["fix1"]: "2020-01-05 10:00:00",
        history["fix2"]: "2020-01-07 10:00:00",
        history["fix3"]: "2020-01-09 10:00:00",
        history["fix4"]: "2020-01-11 10:00:00",
    }
    rows = []
    cid = 0
    for name, commit, message in history["commits"]:
        cid += 1
        rows.append({
            "id": cid, "project_id": 1, "commit_hash": commit.hexsha,
            "short_hash": commit.hexsha[:8], "commit_message": message,
            "commit_time": datetime.strptime(times[commit.hexsha], "%Y-%m-%d %H:%M:%S"),
            "defect_label": None, "label_source": None,
        })
    # feature commit（非 fix）也需要在 DB 中（blame 目标的正常匹配）
    repo = Repo(history["dir"])
    feature_sha = repo.commit(history["fix1"]).parents[0].hexsha
    repo.close()
    rows.insert(1, {
        "id": 100, "project_id": 1, "commit_hash": feature_sha,
        "short_hash": feature_sha[:8],
        "commit_message": "feature: save service and helpers",
        "commit_time": datetime.strptime("2020-01-03 10:00:00", "%Y-%m-%d %H:%M:%S"),
        "defect_label": None, "label_source": None,
    })
    history["feature_sha"] = feature_sha
    # 不存在的 fix commit（Git 失败隔离）
    rows.append({
        "id": 200, "project_id": 1,
        "commit_hash": "0123456789abcdef0123456789abcdef01234567",
        "short_hash": "01234567",
        "commit_message": "fix impossible ghost commit",
        "commit_time": datetime.strptime("2020-01-12 10:00:00", "%Y-%m-%d %H:%M:%S"),
        "defect_label": None, "label_source": None,
    })
    rows.sort(key=lambda r: r["commit_time"])
    return rows


def _run(history, tmp_path, force_refresh=False):
    cache_root = tmp_path / "cache"
    import app.szz.szz_cache as sc
    # 重定向缓存路径，测试产物不污染 data/szz
    sc.SZZ_DIFF_CACHE_DIR = cache_root / "diff"
    sc.SZZ_BLAME_CACHE_DIR = cache_root / "blame"

    project = {"id": 1, "project_name": "SZZ Test Project",
               "local_path": "./repositories/szz-test"}
    cache = SzzCache("testhist", force_refresh=force_refresh)
    result = pl.run_szz_for_project(
        project=project, repo_dir=history["dir"],
        commit_rows=_db_rows(history),
        min_confidence="LOW", force_refresh=force_refresh, cache=cache,
    )
    return result


# ---------------------------------------------------------------
# 6/12/14/16/17. 主流水线 + 聚合
# ---------------------------------------------------------------

def test_szz_pipeline_end_to_end(history, tmp_path):
    result = _run(history, tmp_path)
    r = result.report

    assert r["commit_total"] == 7
    assert r["bugfix_candidate_count"] == 5
    assert r["processed_fix_commit_count"] == 4
    # 20. 幽灵 fix 失败不影响整批
    assert r["failed_fix_commits"] == 1
    assert r["error_count"] >= 1
    assert any(e["commit"].startswith("01234567") for e in r["errors"])

    # 7. 纯空白行过滤；10/12. 二进制 / 整文件删除跳过
    assert r["whitespace_only_lines"] >= 1
    assert r["skipped_files"].get("BINARY_FILE") == 1
    assert r["skipped_files"].get("FULL_FILE_DELETE") == 1

    # 分析的有效删除代码行：fix1 Service 3代码+1注释 + Main 1代码，fix2 1，fix3 1
    assert r["deleted_code_lines_analyzed"] == 7
    assert r["comment_evidence_lines"] == 1
    assert r["total_blame_lines"] == 7
    assert r["blame_success_count"] == 7
    assert r["blame_failure_count"] == 0
    assert r["dropped_self_commit"] == 0
    assert r["dropped_future_time"] == 0

    # 16/17. feature 候选：6 行证据 / 3 文件 / 3 个 fix -> HIGH
    feature = next(
        c for c in result.candidates if c["inducing_commit_hash"] == history["feature_sha"]
    )
    assert feature["confidence"] == "HIGH"
    assert feature["evidence_count"] == 6
    assert feature["affected_files"] == 3
    assert feature["fix_commit_count"] == 3
    assert feature["current_defect_label"] == ""
    assert feature["suggested_label"] == 1

    # 14. root 候选必须 LOW
    root_cand = next(
        c for c in result.candidates if c["inducing_commit_hash"] == history["root_sha"]
    )
    assert root_cand["confidence"] == "LOW"
    root_ev = next(
        e for e in result.evidence if e.inducing_commit_hash == history["root_sha"]
    )
    assert "ROOT_COMMIT" in root_ev.reason
    assert root_ev.confidence == "LOW"

    # 8. 注释 evidence 保留但降级
    comment_ev = [e for e in result.evidence if e.line_type == "COMMENT"]
    assert len(comment_ev) == 1 and comment_ev[0].confidence == "LOW"

    # 9. rename 使用父版本旧路径
    rename_ev = [e for e in result.evidence if e.fix_commit_hash == history["fix3"]]
    assert rename_ev and all(e.file_path == "net/Client.java" for e in rename_ev)
    assert rename_ev[0].fix_file_path == "net/ApiClient.java"

    # 12. 所有 inducing 时间必须早于 fix
    fix_times = {row["commit_hash"]: row["commit_time"]
                 for row in _db_rows(history)}
    for e in result.evidence:
        assert datetime.strptime(e.blame_time, "%Y-%m-%d %H:%M:%S") < \
            fix_times[e.fix_commit_hash]

    # 置信度分布含 LOW（root）
    dist = r["confidence_distribution"]
    assert dist["HIGH"] >= 1 and dist["LOW"] >= 1
    assert r["unlabeled_inducing_candidates"] == r["unique_inducing_candidates"]
    assert r["existing_label_conflicts"] == 0


# ---------------------------------------------------------------
# 13. self commit 过滤（blame 返回 fix 自身时丢弃）
# ---------------------------------------------------------------

def test_self_inducing_filtered(history, tmp_path, monkeypatch):
    # 构造最小 2 提交仓库：fix 删除一行，monkeypatch blame 返回 fix 自己
    repo_dir = tmp_path / "selfrepo"
    repo = Repo.init(repo_dir)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "T")
        cw.set_value("user", "email", "t@t")
    _write(repo_dir, "a.py", b"x = 1\n")
    repo.index.add(["a.py"])
    c0 = repo.index.commit("init", author_date="2021-01-01T10:00:00",
                           commit_date="2021-01-01T10:00:00")
    _write(repo_dir, "a.py", b"x = 2\n")
    repo.index.add(["a.py"])
    c1 = repo.index.commit("fix self blame case", author_date="2021-01-02T10:00:00",
                           commit_date="2021-01-02T10:00:00")
    repo.close()

    rows = [
        {"id": 1, "project_id": 1, "commit_hash": c0.hexsha, "short_hash": c0.hexsha[:8],
         "commit_message": "init", "commit_time": datetime(2021, 1, 1),
         "defect_label": None, "label_source": None},
        {"id": 2, "project_id": 1, "commit_hash": c1.hexsha, "short_hash": c1.hexsha[:8],
         "commit_message": "fix self blame case", "commit_time": datetime(2021, 1, 2),
         "defect_label": None, "label_source": None},
    ]

    def fake_blame(repo, parent, path, **kwargs):
        return {1: BlameRecord(
            line=1, sha=c1.hexsha, boundary=False,
            author="T", committer_time=1609581600,
        )}

    monkeypatch.setattr(pl, "blame_parent_file", fake_blame)
    import app.szz.szz_cache as sc
    sc.SZZ_DIFF_CACHE_DIR = tmp_path / "selftest_cache" / "diff"
    sc.SZZ_BLAME_CACHE_DIR = tmp_path / "selftest_cache" / "blame"
    result = pl.run_szz_for_project(
        project={"id": 1, "project_name": "self", "local_path": "./repositories/x"},
        repo_dir=repo_dir, commit_rows=rows, min_confidence="LOW",
        cache=SzzCache("selftest"),
    )
    assert result.evidence == []
    assert result.report["dropped_self_commit"] == 1


# ---------------------------------------------------------------
# 20b. 非 UTF-8 Git 内容不得让整个 fix 提交失败
# ---------------------------------------------------------------

def test_safe_text_replaces_surrogate():
    from app.szz.git_szz import _safe_text
    out = _safe_text("abc\udcc9def")
    assert "\udcc9" not in out
    out.encode("utf-8")  # 结果必须可写 UTF-8


# ---------------------------------------------------------------
# 11b. blame -w 时 porcelain orig/final 行号错位必须用 final
# ---------------------------------------------------------------

def test_blame_porcelain_uses_final_line_numbers(tmp_path):
    # root 中 buggy 位于第 1 行；之后上方插入 3 行；fix 删除它时父版本行号为 4。
    # git blame -w 输出 orig=1(final 来自 root)，final=4（父版本实际行号）。
    repo_dir = tmp_path / "blamerepo"
    repo = Repo.init(repo_dir)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "T")
        cw.set_value("user", "email", "t@t")
    _write(repo_dir, "m.py", b"buggy = 1\n")
    repo.index.add(["m.py"])
    c0 = repo.index.commit("init", author_date="2021-01-01T10:00:00",
                           commit_date="2021-01-01T10:00:00")
    _write(repo_dir, "m.py", b"# header one\n# header two\n# header three\nbuggy = 1\n")
    repo.index.add(["m.py"])
    c1 = repo.index.commit("add headers", author_date="2021-01-02T10:00:00",
                           commit_date="2021-01-02T10:00:00")
    _write(repo_dir, "m.py", b"# header one\n# header two\n# header three\nbuggy = 2\n")
    repo.index.add(["m.py"])
    c2 = repo.index.commit("fix the buggy value", author_date="2021-01-03T10:00:00",
                           commit_date="2021-01-03T10:00:00")
    repo.close()

    repo = Repo(repo_dir)
    try:
        recs = blame_parent_file(repo, c1.hexsha, "m.py")
        assert 4 in recs
        assert recs[4].sha == c0.hexsha
    finally:
        repo.close()


# ---------------------------------------------------------------
# 6. Diff 删除行提取（含父版本行号）
# ---------------------------------------------------------------

def test_diff_deleted_lines_have_parent_numbers(history):
    repo = Repo(history["dir"])
    try:
        parent = repo.commit(history["fix1"]).parents[0].hexsha
        changes = get_fix_file_changes(repo, parent, history["fix1"])
    finally:
        repo.close()
    by_path = {c.old_path: c for c in changes}
    svc = by_path["src/service/Service.java"]
    assert svc.change_type == "MODIFY"
    deleted = svc.deleted
    # 父版本行号严格递增且为正数；含 1 行 COMMENT 与 3 行 CODE
    lines = [d.parent_line for d in deleted]
    assert lines == sorted(lines) and all(n > 0 for n in lines)
    assert sum(1 for d in deleted if d.line_type == "CODE") == 3
    assert sum(1 for d in deleted if d.line_type == "COMMENT") == 1


# ---------------------------------------------------------------
# 18/19. 缓存命中 / 未命中
# ---------------------------------------------------------------

def test_cache_hit_on_second_run(history, tmp_path):
    # 两次运行必须共用同一缓存目录
    base = tmp_path / "shared"
    r1 = _run(history, base)
    assert r1.report["cache"]["diff_miss"] >= 4
    assert r1.report["cache"]["blame_miss"] >= 1
    r2 = _run(history, base)
    assert r2.report["cache"]["diff_hit"] >= 4
    assert r2.report["cache"]["blame_hit"] >= 1
    assert r2.report["cache"]["blame_miss"] == 0


# ---------------------------------------------------------------
# 21/22/23. 三个 CSV + 审计文件正确性
# ---------------------------------------------------------------

def test_export_files(history, tmp_path):
    result = _run(history, tmp_path / "exp")
    out = tmp_path / "out"
    paths = export_all(
        result,
        bugfix_csv=out / "szz_bugfix_candidates.csv",
        bugfix_json=out / "szz_bugfix_candidates.json",
        candidates_csv=out / "szz_inducing_candidates.csv",
        evidence_csv=out / "szz_evidence.csv",
        review_csv=out / "szz_review.csv",
        report_json=out / "szz_report.json",
    )

    with open(paths["candidates_csv"], encoding="utf-8-sig", newline="") as fh:
        cands = list(csv.DictReader(fh))
    feature = next(c for c in cands if c["inducing_commit_hash"] == history["feature_sha"])
    assert feature["confidence"] == "HIGH"
    assert feature["suggested_label"] == "1"
    assert set([
        "project_id", "inducing_commit_id", "inducing_commit_hash",
        "inducing_commit_time", "inducing_commit_message",
        "fix_commit_count", "evidence_count", "affected_files",
        "confidence", "current_defect_label", "current_label_source",
        "suggested_label", "fix_commit_hashes",
    ]).issubset(cands[0].keys())

    with open(paths["evidence_csv"], encoding="utf-8-sig", newline="") as fh:
        evs = list(csv.DictReader(fh))
    assert len(evs) == 7
    assert all(e["db_commit_missing"] in ("True", "False") for e in evs)
    assert any(e["line_type"] == "COMMENT" for e in evs)
    assert all(int(e["line_number_parent"]) > 0 for e in evs)

    with open(paths["review_csv"], encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        review_cols = reader.fieldnames
        review = list(reader)
    assert {"review_result", "review_note"}.issubset(review_cols)
    assert all(r["review_result"] == "" and r["review_note"] == "" for r in review)
    assert any(r["confidence"] == "HIGH" for r in review)

    with open(paths["bugfix_csv"], encoding="utf-8-sig", newline="") as fh:
        audit = list(csv.DictReader(fh))
    assert len(audit) == 7
    assert sum(1 for r in audit if r["is_bugfix_candidate"] == "1") == 5
    ghost = next(r for r in audit if r["commit_id"] == "200")
    assert ghost["is_bugfix_candidate"] == "1"
    feature_audit = next(r for r in audit if r["commit_id"] == "100")
    assert feature_audit["is_bugfix_candidate"] == "0"
    assert feature_audit["excluded_reason"] == ""
    assert feature_audit["matched_keywords"] == ""
