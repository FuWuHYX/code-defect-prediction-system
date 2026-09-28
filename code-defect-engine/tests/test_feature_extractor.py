"""Commit 特征提取测试。

重点覆盖：
- 单文件 / 多文件 Commit 的 nf/nd/entropy
- 首个 Commit 无父提交不报错，历史特征全 0
- 二进制文件不触发 UnicodeDecodeError
- exp/rexp/sexp/ndev/nuc/age 只使用目标 Commit 之前的历史（防数据泄漏）
- 空修改 Commit（--allow-empty 语义）各指标为 0
- Java / Python 复杂度与方法数轻量解析
"""

import math
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from git import Actor, Repo

from app.core.config import settings
from app.feature import complexity_analyzer
from app.feature.feature_extractor import extract_features
from app.feature.feature_utils import count_loc
from main import app

REPO_NAME = "feat_scene"
LOCAL_PATH = f"./repositories/{REPO_NAME}"

ALICE = Actor("Alice", "alice@example.com")
BOB = Actor("Bob", "bob@example.com")
CAROL = Actor("Carol", "carol@example.com")

# ---- 各版本源码内容 ----
APP_V1 = "def foo(x):\n    if x > 0:\n        return x\n"
APP_V2 = (
    "def foo(x):\n    if x > 0:\n        return x + 1\n\n\ndef extra():\n    return 2\n"
)
APP_V3 = (
    "def foo(x):\n    if x > 0:\n        return x + 1\n    return 0\n\n"
    "def extra():\n    return 2\n"
)
APP_T = (
    "def foo(x):\n    if x > 0:\n        for i in range(x):\n            print(i)\n    return x\n\n"
    "async def bar():\n    return 1\n"
)
UTIL_T = "def helper():\n    return 42\n"

SERVICE_V1 = (
    "public class Service {\n"
    "    public void init() {\n"
    '        System.out.println("init");\n'
    "    }\n\n"
    "    public String hello() {\n"
    '        return "hello";\n'
    "    }\n"
    "}\n"
)
SERVICE_V2 = (
    "public class Service {\n"
    "    public void init() {\n"
    '        System.out.println("init");\n'
    "    }\n\n"
    "    public String hello() {\n"
    '        return "hello";\n'
    "    }\n\n"
    "    public void extra() {\n"
    "    }\n"
    "}\n"
)
SERVICE_T = (
    "public class Service {\n"
    "    public void doWork(String s) {\n"
    "        if (s == null || s.isEmpty()) {\n"
    "            return;\n"
    "        }\n"
    "        for (int i = 0; i < 1; i++) {\n"
    "            System.out.println(s);\n"
    "        }\n"
    "    }\n\n"
    "    private String name() {\n"
    '        return "x";\n'
    "    }\n"
    "}\n"
)

BINARY_V1 = b"\x89PNG\r\n\x1a\n\x00\x00binary-v1"
BINARY_T = b"\x89PNG\r\n\x1a\n\x00\x00binary-v2-with-more-bytes"


@pytest.fixture(scope="module")
def scene_repo():
    """构造带时间线、多开发者、二进制文件的场景仓库。

    时间线（2024）：
        r1 01-01 alice  根提交：app.py / Service.java / README.md / logo.png
        r2 02-01 alice  仅修改 app.py（单文件 Commit）
        r3 03-01 bob    修改 Service.java
        r4 04-01 carol  修改 app.py
        r5 05-15 alice  新增 docs/guide.md（90 天窗口内、其他子系统）
        T  06-01 alice  多文件目标 Commit
        F  07-01 alice  T 之后的未来提交（防泄漏测试）
        E  07-05 alice  空修改 Commit
    """
    dst = Path(settings.REPOSITORIES_DIR) / REPO_NAME
    if dst.exists():
        force_rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)

    repo = Repo.init(dst)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "test")
        cw.set_value("user", "email", "test@example.com")
    repo.git.branch("-M", "main")

    def write(rel, content):
        p = dst / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")

    def commit(files, msg, actor, day, empty=False):
        if files:
            repo.index.add(files)
        iso = datetime(2024, day[0], day[1]).strftime("%Y-%m-%dT%H:%M:%S")
        return repo.index.commit(
            msg, author=actor, committer=actor,
            author_date=iso, commit_date=iso,
        ).hexsha

    write("src/app.py", APP_V1)
    write("src/Service.java", SERVICE_V1)
    write("README.md", "# demo\n")
    write("assets/logo.png", BINARY_V1)
    r1 = commit(["src/app.py", "src/Service.java", "README.md", "assets/logo.png"],
                "root", ALICE, (1, 1))

    write("src/app.py", APP_V2)
    r2 = commit(["src/app.py"], "app v2", ALICE, (2, 1))

    write("src/Service.java", SERVICE_V2)
    r3 = commit(["src/Service.java"], "service by bob", BOB, (3, 1))

    write("src/app.py", APP_V3)
    r4 = commit(["src/app.py"], "app by carol", CAROL, (4, 1))

    write("docs/guide.md", "# guide\n")
    r5 = commit(["docs/guide.md"], "docs by alice", ALICE, (5, 15))

    write("src/app.py", APP_T)
    write("src/Service.java", SERVICE_T)
    write("src/util.py", UTIL_T)
    write("assets/logo.png", BINARY_T)
    write("README.md", "# demo changed\n")
    target = commit(
        ["src/app.py", "src/Service.java", "src/util.py", "assets/logo.png", "README.md"],
        "target multi-file", ALICE, (6, 1),
    )

    # —— 未来提交（在目标特征提取时绝不能计入）——
    future = APP_T + "\n# future change by alice\n"
    write("src/app.py", future)
    f1 = commit(["src/app.py"], "future 1", ALICE, (7, 1))
    write("docs/guide.md", "# guide updated\n")
    f2 = commit(["docs/guide.md"], "future 2", ALICE, (7, 2))

    empty = commit([], "empty commit", ALICE, (7, 5), empty=True)

    try:
        yield {
            "repo": repo,
            "root": r1,
            "single": r2,
            "target": target,
            "future": [f1, f2],
            "empty": empty,
        }
    finally:
        # Windows 下 .git 对象可能为只读、GitPython 句柄延迟释放：
        # 先关闭仓库，再以强制改写权限的方式清理，避免 PermissionError
        try:
            repo.close()
        except Exception:
            pass
        gc_collect()
        force_rmtree(dst)


def force_rmtree(path: Path):
    def on_error(func, target, exc_info):
        import os
        import stat
        try:
            os.chmod(target, stat.S_IWRITE)
        except OSError:
            pass
        try:
            func(target)
        except OSError:
            # 句柄延迟释放时再兜底重试一次
            pass

    import time
    for _ in range(3):
        if not path.exists():
            return
        shutil.rmtree(path, ignore_errors=False, onerror=on_error)
        time.sleep(0.2)


def gc_collect():
    import gc
    gc.collect()


def _features(commit_hash):
    return extract_features(LOCAL_PATH, commit_hash)


# ---------------------------------------------------------------------------
# 当前 Commit 修改范围
# ---------------------------------------------------------------------------

def test_single_file_commit(scene_repo):
    r = _features(scene_repo["single"])
    b = r.change_behavior_features
    assert b.nf == 1
    assert b.nd >= 1
    assert b.entropy == 0.0


def test_multi_file_commit_scope(scene_repo):
    r = _features(scene_repo["target"])
    b = r.change_behavior_features
    assert b.nf == 5
    # src / assets / 根目录(".")
    assert b.nd == 3
    assert b.ns == 3
    # 多文件且修改量不均匀时熵必然大于 0、小于 log2(nf)
    assert 0 < b.entropy < math.log2(5)


def test_la_ld_independent_from_diff(scene_repo):
    r = _features(scene_repo["target"])
    c = r.code_features
    assert c.la > 0
    assert c.ld > 0
    # 目标提交中 util.py 为新增、logo.png 为二进制（0 行）
    assert r.change_behavior_features.nf == 5


# ---------------------------------------------------------------------------
# 首个 Commit / 二进制 / 空修改
# ---------------------------------------------------------------------------

def test_root_commit_no_parent(scene_repo):
    r = _features(scene_repo["root"])
    c, b = r.code_features, r.change_behavior_features
    # 无父提交：LT 与全部历史特征为 0
    assert c.lt == 0
    assert b.nuc == 0 and b.age == 0 and b.ndev == 0
    assert b.exp == 0 and b.rexp == 0 and b.sexp == 0
    # 根提交 4 个文件（含二进制 logo.png），结构特征仍可正常计算
    assert b.nf == 4
    assert c.complexity > 0
    assert c.method_count > 0


def test_binary_file_no_decode_error(scene_repo):
    # 目标提交修改了含 NUL 字节的 PNG；若按文本解码会抛 UnicodeDecodeError
    r = _features(scene_repo["target"])
    assert r.code_features.lt >= 0
    assert r.commit_hash == scene_repo["target"]


def test_empty_commit_all_zero(scene_repo):
    r = _features(scene_repo["empty"])
    c, b = r.code_features, r.change_behavior_features
    assert b.nf == 0
    assert b.entropy == 0
    assert c.lt == 0
    assert c.complexity == 0
    assert c.method_count == 0
    assert c.la == 0 and c.ld == 0


# ---------------------------------------------------------------------------
# LT / Complexity / Method Count
# ---------------------------------------------------------------------------

def test_lt_uses_parent_versions(scene_repo):
    r = _features(scene_repo["target"])
    # 仅源代码文件：app.py 父版本 + Service.java 父版本（util.py 新增计 0）
    expected_lt = count_loc(APP_V3) + count_loc(SERVICE_V2)
    assert r.code_features.lt == float(expected_lt)


def test_complexity_and_method_totals(scene_repo):
    r = _features(scene_repo["target"])
    c = r.code_features
    # app.py=3（1+if+for） util.py=1 Service.java=4（1+if+||+for）
    assert c.complexity == 8
    # app 2 + util 1 + Service 2
    assert c.method_count == 5


def test_complexity_analyzer_unit():
    py = "def f():\n    if a:\n        for i in x:\n            pass\n    elif b:\n        return\n"
    cx, methods = complexity_analyzer.analyze_source(".py", py)
    assert cx == 1 + 1 + 1 + 1  # if + for + elif
    assert methods == 1

    java = (
        "public class A {\n"
        "    public void m(int x) {\n"
        "        if (x > 0 && x < 9) {\n"
        "            return;\n"
        "        }\n"
        "    }\n"
        "}\n"
    )
    cx, methods = complexity_analyzer.analyze_source(".java", java)
    assert cx == 1 + 1 + 1  # if + &&
    assert methods == 1

    assert complexity_analyzer.analyze_source(".md", "# title\n") == (0, 0)
    assert complexity_analyzer.analyze_source(".py", "") == (0, 0)


# ---------------------------------------------------------------------------
# 历史行为特征（含防数据泄漏）
# ---------------------------------------------------------------------------

def test_history_features_use_only_past(scene_repo):
    """目标在 06-01；仓库中已存在 07-01/07-02 的未来提交，特征不得受影响。"""
    r = _features(scene_repo["target"])
    b = r.change_behavior_features

    # nuc：app.py 3 次（r1/r2/r4）+ Service 2 次（r1/r3）
    #      + README 1 次（r1）+ logo.png 1 次（r1）= 7
    assert b.nuc == 7

    # age：app 61 天 + Service 92 天 + README/logo 各 152 天，平均 114.25
    assert b.age == pytest.approx(114.25, abs=0.01)

    # ndev：alice / bob / carol
    assert b.ndev == 3

    # exp：alice 此前只有 r1 / r2 / r5 三个提交
    assert b.exp == 3
    # rexp：近 90 天窗口内只有 r5（05-15）
    assert b.rexp == 1
    # sexp：alice 在 src 子系统的历史提交只有 r1 / r2（r5 在 docs 不算）
    assert b.sexp == 2


def test_no_future_leakage_when_extracting_after_future_exists(scene_repo):
    # 未来提交已存在；再次提取目标，exp 系列必须与未来提交数量无关
    r1 = _features(scene_repo["target"])
    assert r1.change_behavior_features.exp == 3
    assert r1.change_behavior_features.rexp == 1
    assert r1.change_behavior_features.sexp == 2
    assert r1.change_behavior_features.nuc == 7


def test_age_skips_never_modified_files(scene_repo):
    # 目标中新增的 src/util.py 无历史；age 计算跳过它而不是报错或变成负数
    r = _features(scene_repo["target"])
    assert r.change_behavior_features.age > 0


def test_bad_repo_and_bad_commit():
    from app.feature.feature_extractor import FeatureExtractError

    with pytest.raises(FeatureExtractError):
        extract_features("./repositories/not-exist-xyz", "0" * 40)
    with pytest.raises(FeatureExtractError):
        extract_features(LOCAL_PATH, "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")


# ---------------------------------------------------------------------------
# API 契约
# ---------------------------------------------------------------------------

def test_api_success_contract(scene_repo):
    client = TestClient(app)
    resp = client.post("/api/engine/features/extract", json={
        "projectId": 1,
        "commitId": 10,
        "localPath": LOCAL_PATH,
        "commitHash": scene_repo["target"],
        "featureVersion": "v1",
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["commitId"] == 10
    assert data["featureVersion"] == "v1"
    assert set(data["codeFeatures"].keys()) == {"la", "ld", "lt", "complexity", "methodCount"}
    assert set(data["changeBehaviorFeatures"].keys()) == {
        "nf", "nd", "ns", "entropy", "nuc", "age", "ndev", "exp", "rexp", "sexp",
    }


def test_api_failure_returns_code_500():
    client = TestClient(app)
    resp = client.post("/api/engine/features/extract", json={
        "localPath": "./repositories/not-exist-xyz",
        "commitHash": "0" * 40,
    })
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] == 500
    assert "feature extract failed" in body["message"]
