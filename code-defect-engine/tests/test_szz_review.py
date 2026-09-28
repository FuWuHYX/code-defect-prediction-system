"""SZZ 人工审核回写保护测试（任务测试项 24-30 + 本阶段审计/事务/CLI 要求）。

用 FakeConn 模拟 MySQL，验证：
  dry-run 不写库；ACCEPT+NULL 才能写 SZZ=1；REJECT/UNCERTAIN/空值不写；
  MANUAL/DATASET 永不覆盖；已有 SZZ 不重复写；非 NULL 标签冲突拒绝；
  apply 前二次校验拦截并发状态变化；逐条事务（单条失败不破坏整批）；
  全行审计 JSON/CSV 字段完整；标签分布统计正确；CLI --dry-run / --apply。
"""

import csv
import importlib
import json
import sys
from pathlib import Path

import pytest

from app.szz import review_import as ri

REVIEW_COLUMNS = [
    "inducing_commit_id", "commit_hash", "commit_time", "commit_message",
    "fix_commit_hashes", "evidence_count", "affected_files", "confidence",
    "current_defect_label", "current_label_source", "suggested_label",
    "review_result", "review_note",
]


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = 0
        self._result = None
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        params = params or ()
        compact = " ".join(sql.split())
        if compact.startswith("SELECT id, commit_hash"):
            # build_import_plan 用
            self._result = self.conn.rows.get(int(params[0]))
            self._rows = []
            return
        if compact.startswith("SELECT id, defect_label"):
            # apply 二次校验（FOR UPDATE）；允许注入并发状态变化
            row = self.conn.rows.get(int(params[0]))
            if self.conn.on_lock_select is not None:
                self.conn.on_lock_select(int(params[0]), row)
            self._result = row
            self._rows = []
            return
        if "GROUP BY defect_label, label_source" in compact:
            agg = {}
            for row in self.conn.rows.values():
                if int(row.get("is_deleted") or 0) == 1:
                    continue
                key = (row["defect_label"], row["label_source"])
                agg[key] = agg.get(key, 0) + 1
            self._rows = [
                {"defect_label": k[0], "label_source": k[1], "c": v}
                for k, v in agg.items()
            ]
            self._result = None
            return
        if compact.startswith("UPDATE commit_info"):
            commit_id = int(params[1])
            source, row = params[0], self.conn.rows.get(commit_id)
            ok = (
                row is not None and int(row.get("is_deleted") or 0) == 0
                and row["defect_label"] is None
                and (row["label_source"] is None
                     or row["label_source"] not in ("MANUAL", "DATASET"))
            )
            if ok:
                row["defect_label"] = 1
                row["label_source"] = source
                self.rowcount = 1
                self.conn.updates.append((commit_id, source))
            else:
                self.rowcount = 0

    def fetchone(self):
        return self._result

    def fetchall(self):
        return self._rows


class FakeConn:
    def __init__(self, rows, on_lock_select=None):
        self.rows = rows
        self.updates = []
        self.commits = 0
        self.rollbacks = 0
        self.on_lock_select = on_lock_select

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


def _row(commit_id, review_result, label=None, source=None, deleted=0):
    return {
        "inducing_commit_id": str(commit_id),
        "commit_hash": f"hash{commit_id}",
        "commit_time": "2020-01-01 00:00:00",
        "commit_message": f"c{commit_id}",
        "fix_commit_hashes": "f1;f2",
        "evidence_count": "2", "affected_files": "1",
        "confidence": "HIGH",
        "current_defect_label": "" if label is None else str(label),
        "current_label_source": source or "",
        "suggested_label": "1",
        "review_result": review_result, "review_note": "",
    }


def _db_rows(extra_ids=()):
    rows = {
        1: {"id": 1, "commit_hash": "hash1", "defect_label": None,
            "label_source": None, "is_deleted": 0},
        2: {"id": 2, "commit_hash": "hash2", "defect_label": 1,
            "label_source": "MANUAL", "is_deleted": 0},
        3: {"id": 3, "commit_hash": "hash3", "defect_label": 0,
            "label_source": "DATASET", "is_deleted": 0},
        4: {"id": 4, "commit_hash": "hash4", "defect_label": 1,
            "label_source": "SZZ", "is_deleted": 0},
        5: {"id": 5, "commit_hash": "hash5", "defect_label": None,
            "label_source": None, "is_deleted": 0},
        6: {"id": 6, "commit_hash": "hash6", "defect_label": None,
            "label_source": None, "is_deleted": 0},
        7: {"id": 7, "commit_hash": "hash7", "defect_label": 0,
            "label_source": None, "is_deleted": 0},
        9: {"id": 9, "commit_hash": "hash9", "defect_label": None,
            "label_source": None, "is_deleted": 0},
        10: {"id": 10, "commit_hash": "hash10", "defect_label": None,
             "label_source": None, "is_deleted": 0},
    }
    for cid in extra_ids:
        rows[cid] = {"id": cid, "commit_hash": f"hash{cid}", "defect_label": None,
                     "label_source": None, "is_deleted": 0}
    return rows


@pytest.fixture()
def review_file(tmp_path):
    path = tmp_path / "szz_review.csv"
    rows = [
        _row(1, "ACCEPT"),                                  # NULL -> 可写
        _row(2, "ACCEPT", label=1, source="MANUAL"),        # 保护
        _row(3, "ACCEPT", label=0, source="DATASET"),       # 保护
        _row(4, "ACCEPT", label=1, source="SZZ"),           # 已有 SZZ
        _row(5, "REJECT"),                                  # 拒绝
        _row(6, "UNCERTAIN"),                               # 存疑
        _row(7, "ACCEPT", label=0),                         # 非空标签冲突
        _row(8, "ACCEPT"),                                  # DB 不存在 -> error
        _row(9, ""),                                        # 未审核（空值）
        _row(10, "MAYBE"),                                  # 非法结果
    ]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


# ---------------------------------------------------------------
# dry-run 分类统计（不写库）
# ---------------------------------------------------------------

def test_dry_run_writes_nothing(review_file):
    conn = FakeConn(_db_rows())
    plan = ri.build_import_plan(conn, review_file)
    s = plan.summary()
    assert s["total_rows"] == 10
    # 合法 ACCEPT 行：1,2,3,4,7,8 共 6（8 是 DB 缺失的 ACCEPT）
    assert s["accept_count"] == 6
    assert s["reject_count"] == 1
    assert s["uncertain_count"] == 1
    assert s["unreviewed_count"] == 1
    assert s["invalid_count"] == 1
    assert s["would_write_szz_positive"] == 1
    assert s["skip_protected_manual_dataset"] == 2
    assert s["skip_already_szz"] == 1
    assert s["skip_label_conflict"] == 1
    assert s["skipped_existing_label"] == 2
    assert s["errors"] == 2                  # DB 不存在 + 非法 review_result
    assert conn.updates == [] and conn.commits == 0
    assert conn.rows[2]["defect_label"] == 1
    assert conn.rows[3]["defect_label"] == 0


# ---------------------------------------------------------------
# --apply：只写 ACCEPT + NULL；其余一律不写
# ---------------------------------------------------------------

def test_apply_only_accept_null_writes_szz(review_file, tmp_path):
    conn = FakeConn(_db_rows())
    plan = ri.build_import_plan(conn, review_file)
    ri.apply_import_plan(conn, plan, audit_path=tmp_path / "legacy_audit.json")

    assert conn.updates == [(1, "SZZ")]
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert conn.rows[1]["defect_label"] == 1
    assert conn.rows[1]["label_source"] == "SZZ"
    # REJECT / UNCERTAIN / 空值未动
    assert conn.rows[5]["defect_label"] is None
    assert conn.rows[6]["defect_label"] is None
    assert conn.rows[9]["defect_label"] is None
    # MANUAL / DATASET 未动
    assert conn.rows[2]["label_source"] == "MANUAL"
    assert conn.rows[3]["label_source"] == "DATASET"
    # 冲突行保持 0
    assert conn.rows[7]["defect_label"] == 0

    legacy = json.loads((tmp_path / "legacy_audit.json").read_text(encoding="utf-8"))
    assert legacy["applied_rows"][0]["commit_id"] == 1


def test_reapply_same_plan_does_not_duplicate(review_file):
    conn = FakeConn(_db_rows())
    plan = ri.build_import_plan(conn, review_file)
    ri.apply_import_plan(conn, plan)
    assert conn.updates == [(1, "SZZ")]
    # 再次 apply（模拟重复跑脚本）：二次校验识别 ALREADY_SZZ，拦截回滚
    ri.apply_import_plan(conn, plan)
    assert conn.updates == [(1, "SZZ")]
    assert conn.rollbacks >= 1
    assert any(e.get("reason") == ri.REASON_ALREADY_SZZ for e in plan.errors)


# ---------------------------------------------------------------
# apply 前二次校验：并发/状态变化时跳过该条，整批继续（独立事务）
# ---------------------------------------------------------------

def test_apply_revalidates_state_change_and_continues(tmp_path):
    # 两个可写行 1、11；11 在 build 之后被其他流程抢先标成 MANUAL
    path = tmp_path / "review2.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REVIEW_COLUMNS)
        w.writeheader()
        w.writerows([_row(1, "ACCEPT"), _row(11, "ACCEPT")])

    conn = FakeConn(_db_rows(extra_ids=(11,)))

    def mutate(commit_id, row):
        if commit_id == 11 and row is not None and row["defect_label"] is None:
            row["defect_label"] = 1
            row["label_source"] = "MANUAL"

    conn.on_lock_select = mutate
    plan = ri.build_import_plan(conn, path)
    assert {i["inducing_commit_id"] for i in plan.actionable} == {"1", "11"}

    ri.apply_import_plan(conn, plan)
    # 1 写入；11 被二次校验拦截
    assert conn.updates == [(1, "SZZ")]
    assert conn.commits == 1          # 只有成功的 1 提交
    assert conn.rollbacks == 1        # 11 回滚
    assert conn.rows[11]["label_source"] == "MANUAL"
    blocked = [e for e in plan.errors if e["inducing_commit_id"] == "11"]
    assert blocked and blocked[0]["reason"] == ri.REASON_PROTECTED_MANUAL


def test_apply_guard_rejected_when_update_matches_nothing(tmp_path):
    # 二次校验通过但 UPDATE 瞬间被并发改写（rowcount=0）：回滚 + GUARD_REJECTED
    path = tmp_path / "review3.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REVIEW_COLUMNS)
        w.writeheader()
        w.writerow(_row(1, "ACCEPT"))

    conn = FakeConn(_db_rows())
    plan = ri.build_import_plan(conn, path)

    # 让 UPDATE 守卫失败（模拟竞态：UPDATE 执行瞬间 label 已被并发流程写成 0）
    orig = FakeCursor.execute

    def execute_with_race(self, sql, params=None):
        compact = " ".join(sql.split())
        if compact.startswith("UPDATE commit_info"):
            conn.rows[1]["defect_label"] = 0
        return orig(self, sql, params)

    FakeCursor.execute = execute_with_race
    try:
        ri.apply_import_plan(conn, plan)
    finally:
        FakeCursor.execute = orig

    assert conn.updates == []
    assert conn.rollbacks == 1
    assert any(e.get("reason") in (ri.REASON_GUARD_REJECTED,
                                   ri.REASON_STATE_CHANGED)
               for e in plan.errors)
    assert conn.rows[1]["defect_label"] == 0


# ---------------------------------------------------------------
# 全行审计 JSON / CSV
# ---------------------------------------------------------------

def test_audit_reports_dry_run(review_file, tmp_path):
    conn = FakeConn(_db_rows())
    plan = ri.build_import_plan(conn, review_file)
    before = ri.label_distribution(conn)
    paths = ri.write_import_reports(
        plan, mode="dry-run", label_before=before, label_after=None,
        json_path=tmp_path / "szz_import_report.json",
        csv_path=tmp_path / "szz_import_report.csv",
    )

    with open(paths["csv"], encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ri.AUDIT_FIELDS
        records = list(reader)
    assert len(records) == 10
    by_id = {r["commit_id"]: r for r in records}
    would = by_id["1"]
    assert would["status"] == ri.STATUS_WOULD_WRITE
    assert would["old_defect_label"] == "" and would["old_label_source"] == ""
    assert would["new_defect_label"] == "1"
    assert would["new_label_source"] == "SZZ"
    assert by_id["2"]["status"] == ri.STATUS_SKIPPED
    assert by_id["2"]["reason"] == ri.REASON_PROTECTED_MANUAL
    assert by_id["3"]["reason"] == ri.REASON_PROTECTED_DATASET
    assert by_id["4"]["reason"] == ri.REASON_ALREADY_SZZ
    assert by_id["5"]["reason"] == ri.REASON_REJECT
    assert by_id["6"]["reason"] == ri.REASON_UNCERTAIN
    assert by_id["9"]["reason"] == ri.REASON_UNREVIEWED
    assert by_id["7"]["reason"] == ri.REASON_LABEL_CONFLICT
    assert by_id["8"]["status"] == ri.STATUS_ERROR
    assert by_id["8"]["reason"] == ri.REASON_NOT_FOUND
    # REJECT 行也记录了只读查到的 old_* 值（不写库）
    assert by_id["5"]["old_defect_label"] == ""

    payload = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    assert payload["mode"] == "dry-run"
    assert payload["label_distribution_before"]["total"] > 0
    assert payload["label_distribution_after"] is None


def test_audit_reports_apply(review_file, tmp_path):
    conn = FakeConn(_db_rows())
    plan = ri.build_import_plan(conn, review_file)
    before = ri.label_distribution(conn)
    ri.apply_import_plan(conn, plan)
    after = ri.label_distribution(conn)
    paths = ri.write_import_reports(
        plan, mode="apply", label_before=before, label_after=after,
        json_path=tmp_path / "r.json", csv_path=tmp_path / "r.csv",
    )
    payload = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    applied = [r for r in payload["records"] if r["status"] == ri.STATUS_APPLIED]
    assert len(applied) == 1
    assert applied[0]["commit_id"] == "1"
    assert applied[0]["old_defect_label"] == ""
    assert applied[0]["new_defect_label"] == "1"
    assert applied[0]["new_label_source"] == "SZZ"
    assert payload["label_distribution_after"]["defect_label_1"] == \
        payload["label_distribution_before"]["defect_label_1"] + 1


# ---------------------------------------------------------------
# 标签分布
# ---------------------------------------------------------------

def test_label_distribution():
    conn = FakeConn(_db_rows())
    dist = ri.label_distribution(conn)
    # DB 夹具共 9 行（8 不存在）：
    # 1(NULL/NULL),2(1/MANUAL),3(0/DATASET),4(1/SZZ),5,6(NULL),7(0/NULL),9,10(NULL)
    assert dist["total"] == 9
    assert dist["defect_label_1"] == 2
    assert dist["defect_label_0"] == 2
    assert dist["defect_label_null"] == 5
    assert dist["label_source_MANUAL"] == 1
    assert dist["label_source_DATASET"] == 1
    assert dist["label_source_SZZ"] == 1
    assert dist["label_source_null"] == 6


# ---------------------------------------------------------------
# CLI：--dry-run 不写库 / --apply 写库
# ---------------------------------------------------------------

def _load_cli_module():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import import_szz_review as cli
    return importlib.reload(cli)


def test_cli_dry_run_does_not_write(review_file, monkeypatch, capsys, tmp_path):
    cli = _load_cli_module()
    conn = FakeConn(_db_rows())
    captured = {}

    def fake_connect():
        return conn

    def fake_write(plan, *, mode, label_before, label_after,
                   json_path=None, csv_path=None):
        captured["mode"] = mode
        captured["before"] = label_before
        captured["after"] = label_after
        return {"json": str(tmp_path / "x.json"), "csv": str(tmp_path / "x.csv")}

    monkeypatch.setattr(
        "app.finetune.data_source.connect_db", fake_connect, raising=False
    )
    monkeypatch.setattr(ri, "write_import_reports", fake_write)
    monkeypatch.setattr(sys, "argv",
                        ["import_szz_review.py", str(review_file), "--dry-run"])
    cli.main()

    out = capsys.readouterr().out
    assert "DRY-RUN" in out
    assert conn.updates == [] and conn.commits == 0
    assert captured["mode"] == "dry-run"
    assert captured["after"] is None


def test_cli_apply_writes(review_file, monkeypatch, capsys, tmp_path):
    cli = _load_cli_module()
    conn = FakeConn(_db_rows())

    def fake_connect():
        return conn

    monkeypatch.setattr(
        "app.finetune.data_source.connect_db", fake_connect, raising=False
    )
    monkeypatch.setattr(ri, "write_import_reports",
                        lambda plan, *, mode, label_before, label_after,
                               json_path=None, csv_path=None:
                        {"json": str(tmp_path / "x.json"),
                         "csv": str(tmp_path / "x.csv")})
    monkeypatch.setattr(sys, "argv",
                        ["import_szz_review.py", str(review_file), "--apply"])
    cli.main()

    out = capsys.readouterr().out
    assert "APPLY" in out and "实际写入 1 行" in out
    assert conn.updates == [(1, "SZZ")]
    assert conn.rows[1]["label_source"] == "SZZ"
