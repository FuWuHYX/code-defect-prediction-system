"""SZZ 缺陷标注 Web 化内部接口测试（不执行真实 git / MySQL，全部 mock）。

覆盖：
- POST /internal/szz/tasks 预检通过 → 后台产出项目级候选 → SUCCESS；
- 项目不存在 / 仓库目录缺失 → code=400；已有任务 → 409；
- GET 任务 404；GET candidates 未运行 404、运行后含证据与决策；
- POST /szz/apply：review 试算不写库；apply 守卫 UPDATE 写 SZZ 标签；
  MANUAL 保护 / label 冲突 / commit 不存在；
- GET /labels/stats 全局与项目级计数；
- 开启内部鉴权后无 X-Engine-Token → 401。
"""

import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.api import szz_label_api as mod
from app.core.config import settings
from app.szz.pipeline import Evidence, SzzResult
from main import ENGINE_TOKEN_HEADER, app

client = TestClient(app)

TEST_TOKEN = "unit-test-engine-internal-token"

PROJECT = {"id": 3, "project_name": "pet", "local_path": "./repositories/pet"}
INDUCING_HASH = "a" * 40
FIX_HASH = "f" * 40


# ---------------------------------------------------------------
# 假 DB 连接
# ---------------------------------------------------------------

class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.rows = []
        self.rowcount = 0
        self.sql = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.sql = sql
        self.params = params
        text = " ".join(sql.split())
        if "FROM project" in text:
            pid = params[0] if params else None
            self.rows = [dict(PROJECT)] if pid == 3 and self.db["project_exists"] else []
        elif "GROUP BY defect_label, label_source" in text:
            self.rows = list(self.db["group_rows"])
        elif "FROM commit_info WHERE id IN" in text:
            # classify_decisions 批量 IN 查询
            self.rows = [
                dict(self.db["commits"][cid])
                for cid in params if cid in self.db["commits"]
            ]
        elif "FROM commit_info" in text:
            cid = params[0]
            row = self.db["commits"].get(cid)
            self.rows = [dict(row)] if row else []
        elif text.startswith("UPDATE commit_info"):
            cid = params[1]
            row = self.db["commits"].get(cid)
            ok = (
                row is not None
                and row["project_id"] == params[2]
                and row["is_deleted"] == 0
                and row["defect_label"] is None
                and (row["label_source"] is None
                     or row["label_source"] not in ("MANUAL", "DATASET"))
            )
            self.rowcount = 1 if ok else 0
            if ok:
                row["defect_label"] = 1
                row["label_source"] = params[0]
                self.db["updates"].append({"sql": text, "params": params})
        elif "szz_review_decision" in text:
            self._handle_decisions(text, params)
        else:
            self.rows = []

    def _handle_decisions(self, text, params):
        """模拟 szz_review_decision 表的内存实现（DDL/查询/upsert/裁剪）。"""
        decisions = self.db.setdefault("decisions", {})
        if text.startswith("CREATE TABLE"):
            self.rows = []
        elif text.startswith("INSERT INTO szz_review_decision"):
            pid, cid, decision, note, commit_hash = params
            decisions[(pid, cid)] = {
                "project_id": pid,
                "commit_id": cid,
                "decision": decision,
                "note": note,
                "commit_hash": commit_hash,
                "updated_at": datetime.now(),
            }
            self.rowcount = 1
            self.rows = []
        elif "FROM szz_review_decision WHERE project_id" in text:
            pid = params[0]
            self.rows = [
                dict(r) for (p, _cid), r in decisions.items() if p == pid
            ]
        elif "szz_review_decision d" in text:
            # _prune_decisions 的 COUNT（返回被保护的未写回 ACCEPT 数）
            # 与 DELETE（实际裁剪）共用同一套规则
            self._prune_decisions(text, params)
        else:
            self.rows = []

    def _prune_decisions(self, text, params):
        decisions = self.db.setdefault("decisions", {})
        # params 形态：(project_id, *valid_ids, REVIEW_ACCEPT)；
        # valid_ids 为空时为 (project_id, REVIEW_ACCEPT)
        pid = params[0]
        if len(params) >= 3:
            valid_ids = set(params[1:-1])
        else:
            valid_ids = set()
        commits = self.db["commits"]

        def is_protected(row):
            c = commits.get(row["commit_id"])
            return (row["decision"] == "ACCEPT"
                    and c is not None and c["defect_label"] is None)

        kept = 0
        to_delete = []
        for (p, cid), row in list(decisions.items()):
            if p != pid or cid in valid_ids:
                continue
            if is_protected(row):
                kept += 1
            else:
                to_delete.append((p, cid))
        if text.startswith("DELETE"):
            for key in to_delete:
                decisions.pop(key, None)
            self.rows = []
        else:
            self.rows = [{"cnt": kept}]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def close(self):
        pass


class FakeConn:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return FakeCursor(self.db)

    def commit(self):
        self.db["committed"] += 1

    def rollback(self):
        pass

    def close(self):
        pass


def _fake_result():
    evidence = Evidence(
        fix_commit_id=20, fix_commit_hash=FIX_HASH,
        inducing_commit_id=101, inducing_commit_hash=INDUCING_HASH,
        file_path="src/Main.java", line_number_parent=12,
        line_content="int x = 1 / 0;", fix_file_path="src/Main.java",
        fix_hunk="@@ -10,3 +10,2 @@", blame_author="alice",
        blame_time="2024-01-01 10:00:00", confidence="HIGH",
        reason="DELETED_CODE_LINE", line_type="CODE", db_commit_missing=False,
    )
    candidate = {
        "project_id": 3, "inducing_commit_id": 101,
        "inducing_commit_hash": INDUCING_HASH,
        "inducing_commit_time": "2024-01-01 10:00:00",
        "inducing_commit_message": "init risky change",
        "fix_commit_count": 1, "fix_commit_hashes": [FIX_HASH],
        "evidence_count": 1, "affected_files": 1, "line_count": 1,
        "confidence": "HIGH", "current_defect_label": "",
        "current_label_source": "", "suggested_label": 1,
    }
    report = {
        "project": {"project_id": 3, "project_name": "pet",
                    "local_path": "./repositories/pet"},
        "exported_candidates": 1,
        "confidence_distribution": {"HIGH": 1, "MEDIUM": 0, "LOW": 0},
        "commit_total": 50, "bugfix_candidate_count": 3,
        "processed_fix_commit_count": 3, "failed_fix_commits": 0,
        "deleted_code_lines_analyzed": 9, "blame_success_count": 8,
        "blame_failure_count": 1, "unique_inducing_candidates": 1,
        "existing_label_conflicts": 0, "existing_positive_consistent": 0,
        "unlabeled_inducing_candidates": 1, "db_missing_evidence": 0,
        "error_count": 0, "runtime_seconds": 0.5,
        "filters": {"limit": None, "min_confidence": "LOW"},
    }
    return SzzResult(project=dict(PROJECT), bugfix_audit=[],
                     evidence=[evidence], candidates=[candidate], report=report)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(mod.registry, "base_dir", tmp_path / "tasks")
    monkeypatch.setattr(mod.registry, "_stores", {})
    monkeypatch.setattr(mod.web_store, "WEB_ROOT", tmp_path / "web")
    monkeypatch.setattr(mod.web_store, "_stats_cache", {})
    monkeypatch.setattr(mod, "resolve_repo_dir",
                        lambda p: tmp_path / "repositories" / "pet")
    (tmp_path / "repositories" / "pet").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(mod, "run_szz", lambda *a, **k: _fake_result())

    db = {
        "project_exists": True,
        "commits": {
            101: {"id": 101, "project_id": 3, "defect_label": None,
                  "label_source": None, "is_deleted": 0,
                  "commit_hash": INDUCING_HASH},
            103: {"id": 103, "project_id": 3, "defect_label": None,
                  "label_source": None, "is_deleted": 0,
                  "commit_hash": "c" * 40},
            104: {"id": 104, "project_id": 3, "defect_label": 1,
                  "label_source": "MANUAL", "is_deleted": 0,
                  "commit_hash": "d" * 40},
            105: {"id": 105, "project_id": 3, "defect_label": 0,
                  "label_source": "", "is_deleted": 0,
                  "commit_hash": "e" * 40},
            106: {"id": 106, "project_id": 9, "defect_label": None,
                  "label_source": None, "is_deleted": 0,
                  "commit_hash": "x" * 40},
        },
        "group_rows": [
            {"defect_label": None, "label_source": None, "c": 2},
            {"defect_label": 1, "label_source": "MANUAL", "c": 1},
            {"defect_label": 0, "label_source": "MANUAL", "c": 1},
        ],
        "updates": [],
        "committed": 0,
        "decisions": {},
    }
    monkeypatch.setattr(mod, "connect_db", lambda: FakeConn(db))
    # web_store 在模块顶部 `from ...data_source import connect_db` 建立了独立
    # 绑定，只 patch API 模块会导致审核决策读写穿透到真实 MySQL（污染开发库且
    # 用例顺序相关），必须一并替换 web_store 命名空间内的 connect_db。
    monkeypatch.setattr(mod.web_store, "connect_db", lambda: FakeConn(db))
    return db


def _wait_terminal(task_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/internal/szz/tasks/{task_id}").json()["data"]
        if body["status"] in ("SUCCESS", "FAILED"):
            return body
        time.sleep(0.03)
    raise AssertionError(f"task {task_id} never reached terminal state")


# ---------------------------------------------------------------
# 任务用例
# ---------------------------------------------------------------

def test_szz_run_success(isolated):
    body = client.post("/internal/szz/tasks", json={"projectId": 3}).json()
    assert body["code"] == 200
    task_id = body["data"]["taskId"]
    assert task_id.startswith("szz_")

    task = _wait_terminal(task_id)
    assert task["status"] == "SUCCESS"
    assert task["percent"] == 100
    assert task["result"]["candidateCount"] == 1
    assert task["result"]["report"]["confidence_distribution"]["HIGH"] == 1
    assert all(s["status"] == "done" for s in task["steps"])


def test_szz_run_project_missing_400(isolated):
    isolated["project_exists"] = False
    body = client.post("/internal/szz/tasks", json={"projectId": 3}).json()
    assert body["code"] == 400
    assert "项目不存在" in body["message"]
    assert mod.registry.store_for(3).list() == []


def test_szz_run_bad_params_422(isolated):
    resp = client.post("/internal/szz/tasks",
                       json={"projectId": 3, "minConfidence": "SUPER"})
    assert resp.status_code == 422


def test_szz_concurrent_409(isolated, monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(mod, "run_szz",
                        lambda *a, **k: gate.wait(timeout=5) or _fake_result())
    first = client.post("/internal/szz/tasks", json={"projectId": 3}).json()
    assert first["code"] == 200
    second = client.post("/internal/szz/tasks", json={"projectId": 3}).json()
    assert second["code"] == 409
    assert second["data"]["taskId"] == first["data"]["taskId"]
    gate.set()
    _wait_terminal(first["data"]["taskId"])


def test_szz_task_404(isolated):
    body = client.get("/internal/szz/tasks/szz_not_exist").json()
    assert body["code"] == 404


# ---------------------------------------------------------------
# 候选 / 审核 / 写回用例
# ---------------------------------------------------------------

def test_candidates_before_run_404(isolated):
    body = client.get("/internal/szz/candidates?projectId=3").json()
    assert body["code"] == 404


def test_candidates_after_run_with_evidence(isolated):
    # 真实跑一遍产物导出（临时 WEB_ROOT）
    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id)

    body = client.get("/internal/szz/candidates?projectId=3").json()
    assert body["code"] == 200
    data = body["data"]
    assert data["total"] == 1
    c = data["candidates"][0]
    assert c["inducingCommitId"] == 101
    assert c["confidence"] == "HIGH"
    assert c["fixCommitHashes"] == [FIX_HASH]
    assert c["evidenceTotal"] == 1
    assert c["evidence"][0]["filePath"] == "src/Main.java"
    assert c["decision"] == ""

    # 置信度筛选
    filtered = client.get(
        "/internal/szz/candidates?projectId=3&confidence=LOW").json()["data"]
    assert filtered["total"] == 0


def test_apply_review_dry_run_does_not_write(isolated):
    # review 模式不要求候选文件存在（save_decisions 要求存在）→ 先产出候选
    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id)

    body = client.post("/internal/szz/apply", json={
        "projectId": 3, "mode": "review",
        "decisions": [
            {"commitId": 101, "decision": "ACCEPT", "note": "证据充分"},
        ],
    }).json()
    assert body["code"] == 200
    data = body["data"]
    assert data["mode"] == "review"
    assert data["accepted"] == 1
    assert data["wouldWrite"] == 1  # 101 当前无标签，可写
    assert isolated["updates"] == []  # dry-run 绝不写库

    # 决策已持久化：候选查询应反映 ACCEPT
    c = client.get(
        "/internal/szz/candidates?projectId=3&decision=ACCEPT").json()["data"]
    assert c["total"] == 1
    assert c["candidates"][0]["note"] == "证据充分"


def test_apply_writes_guarded_szz_labels(isolated, monkeypatch):
    # 候选集合包含 103/104/105（pipeline 正常不会产出 DB 缺失候选，
    # 因此跨项目/不存在的非法提交由 save_decisions 直接 400 拦截）
    def multi_result(*a, **k):
        r = _fake_result()
        r.candidates = []
        for cid, conf in ((103, "HIGH"), (104, "MEDIUM"), (105, "LOW")):
            r.candidates.append({
                "project_id": 3, "inducing_commit_id": cid,
                "inducing_commit_hash": f"{cid:040x}",
                "inducing_commit_time": "2024-01-01 00:00:00",
                "inducing_commit_message": f"candidate {cid}",
                "fix_commit_count": 1, "fix_commit_hashes": [FIX_HASH],
                "evidence_count": 1, "affected_files": 1, "line_count": 1,
                "confidence": conf, "current_defect_label": "",
                "current_label_source": "", "suggested_label": 1,
            })
        r.evidence = []
        return r

    monkeypatch.setattr(mod, "run_szz", multi_result)
    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id)

    body = client.post("/internal/szz/apply", json={
        "projectId": 3, "mode": "apply",
        "decisions": [
            {"commitId": 103, "decision": "ACCEPT"},   # NULL → 写入
            {"commitId": 104, "decision": "ACCEPT"},   # MANUAL 保护
            {"commitId": 105, "decision": "ACCEPT"},   # label=0 冲突
        ],
    }).json()
    assert body["code"] == 200
    data = body["data"]
    assert data["mode"] == "apply"
    assert data["accepted"] == 3
    assert data["rejected"] == 0
    assert data["applied"] == 1
    reasons = {s["commitId"]: s["reason"] for s in data["skipped"]}
    assert reasons[104].startswith("PROTECTED_LABEL_SOURCE")
    assert reasons[105] == "LABEL_CONFLICT"
    assert data["errors"] == []

    # 真实执行了参数化守卫 UPDATE（无字符串拼接），写入值 SZZ
    assert len(isolated["updates"]) == 1
    upd = isolated["updates"][0]
    assert upd["params"][0] == "SZZ"
    assert "defect_label IS NULL" in upd["sql"]
    assert "NOT IN ('MANUAL','DATASET')" in upd["sql"]
    assert isolated["commits"][103]["defect_label"] == 1
    assert isolated["commits"][103]["label_source"] == "SZZ"
    # MANUAL / 冲突行未被改动
    assert isolated["commits"][104]["label_source"] == "MANUAL"
    assert isolated["commits"][105]["defect_label"] == 0

    # 写后统计随响应返回
    stats = data["labelStats"]
    assert stats["total"] == 4
    assert stats["positive"] == 1
    assert stats["negative"] == 1
    assert stats["unlabeled"] == 2
    assert stats["bySource"]["MANUAL"] == 2


def test_apply_rejects_unknown_candidate(isolated):
    # 未运行过 SZZ：commitId 不在候选文件 → 400
    body = client.post("/internal/szz/apply", json={
        "projectId": 3, "mode": "apply",
        "decisions": [{"commitId": 103, "decision": "ACCEPT"}],
    }).json()
    assert body["code"] == 400
    assert "NOT_IN_CANDIDATES" in body["message"]
    assert isolated["updates"] == []


def test_label_stats(isolated):
    body = client.get("/internal/labels/stats").json()
    assert body["code"] == 200
    assert body["data"]["total"] == 4

    body = client.get("/internal/labels/stats?projectId=3").json()
    assert body["data"]["projectId"] == 3


def test_szz_since_after_until_422(isolated):
    resp = client.post("/internal/szz/tasks", json={
        "projectId": 3, "since": "2024-02-01", "until": "2024-01-01",
    })
    assert resp.status_code == 422
    assert "since" in resp.text and "until" in resp.text


def test_szz_valid_date_order_accepted(isolated):
    body = client.post("/internal/szz/tasks", json={
        "projectId": 3, "since": "2024-01-01", "until": "2024-02-01",
    }).json()
    assert body["code"] == 200
    _wait_terminal(body["data"]["taskId"])


def test_apply_decisions_size_cap_422(isolated):
    too_many = [
        {"commitId": 101 + i, "decision": "ACCEPT"} for i in range(501)
    ]
    resp = client.post("/internal/szz/apply", json={
        "projectId": 3, "mode": "review", "decisions": too_many,
    })
    assert resp.status_code == 422


def test_active_task_endpoint_and_resume(isolated):
    # 无活动任务 → data=None
    body = client.get("/internal/szz/tasks/active?projectId=3").json()
    assert body["code"] == 200
    assert body["data"] is None

    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    active = client.get("/internal/szz/tasks/active?projectId=3").json()["data"]
    # 409 接续链路：活动端点必须给出 task_id（任务对象字段与 /tasks/{id} 一致）
    assert active["task_id"] == task_id

    _wait_terminal(task_id)
    body = client.get("/internal/szz/tasks/active?projectId=3").json()
    assert body["data"] is None


def test_run_history_recorded(isolated):
    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id)
    body = client.get("/internal/szz/runs?projectId=3").json()["data"]
    assert len(body["runs"]) == 1
    row = body["runs"][0]
    assert row["taskId"] == task_id
    assert row["candidateCount"] == 1
    assert row["runtimeSeconds"] == 0.5
    assert row["params"]["minConfidence"] == "LOW"


def test_candidates_pagination_and_evidence_limit(isolated):
    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id)

    body = client.get(
        "/internal/szz/candidates?projectId=3&page=1&pageSize=1"
        "&evidenceLimit=999",
    ).json()["data"]
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["pageSize"] == 1
    assert len(body["candidates"]) == 1
    # 证据上限被截断到 200
    assert body["evidenceLimit"] == 200
    # 报告摘要随候选响应下发（含 db_missing_evidence）
    assert "dbMissingEvidence" not in body["report"]
    assert body["report"]["db_missing_evidence"] == 0


def test_reject_memory_kept_across_reruns(isolated):
    task_id = client.post("/internal/szz/tasks",
                          json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id)

    # 驳回一条候选（review 模式同样持久化决策）
    body = client.post("/internal/szz/apply", json={
        "projectId": 3, "mode": "review",
        "decisions": [{
            "commitId": 101, "decision": "REJECT",
            "note": "误报：删除的是调试日志",
        }],
    }).json()
    assert body["code"] == 200
    assert body["data"]["rejected"] == 1

    # 再次运行（候选集合不变）→ 驳回决策必须保留（驳回记忆闭环）
    task_id2 = client.post("/internal/szz/tasks",
                           json={"projectId": 3}).json()["data"]["taskId"]
    _wait_terminal(task_id2)
    c = client.get(
        "/internal/szz/candidates?projectId=3&decision=REJECT").json()["data"]
    assert c["total"] == 1
    assert c["candidates"][0]["decision"] == "REJECT"
    assert c["candidates"][0]["note"] == "误报：删除的是调试日志"


def test_internal_auth_required(monkeypatch, isolated):
    monkeypatch.setattr(settings, "INTERNAL_TOKEN", TEST_TOKEN)
    resp = client.get("/internal/szz/candidates?projectId=3")
    assert resp.status_code == 401
    assert resp.json()["errorCode"] == "ENGINE_UNAUTHORIZED"

    ok = client.get("/internal/szz/candidates?projectId=3",
                    headers={ENGINE_TOKEN_HEADER: TEST_TOKEN})
    # 已运行候选场景外，这里仅验证不再 401（未运行时业务码 404）
    assert ok.status_code == 200
    assert ok.json()["code"] != 401
