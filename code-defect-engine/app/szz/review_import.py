"""人工审核结果回写工具（默认 dry-run，显式 --apply 才写库）。

强制保护：
    1. 只处理 review_result = ACCEPT（REJECT / UNCERTAIN / 空值永不写）；
    2. 只允许写入 defect_label IS NULL 的提交；
    3. label_source = MANUAL / DATASET 的真实标签绝不覆盖；
    4. 已有 label_source = SZZ 的行跳过，避免重复更新；
    5. --apply 时对每条记录再次 SELECT 校验（存在 / 未删除 / 仍为 NULL /
       label_source 未被其他流程改动），UPDATE 自带 IS NULL 守卫，
       逐条事务提交；单条失败只回滚该条并记录审计，不影响整批。

输出全行审计（results/szz_import_report.{json,csv}），字段：
    commit_id / commit_hash / review_result /
    old_defect_label / old_label_source /
    new_defect_label / new_label_source / status / reason

本模块只扩充 defect=1，绝不把未命中提交标为 0。
"""

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.core.logger import get_logger
from app.szz.szz_config import (
    LABEL_SOURCE_SZZ,
    PROTECTED_SOURCES,
    REVIEW_ACCEPT,
    REVIEW_REJECT,
    REVIEW_UNCERTAIN,
    REVIEW_VALID,
    SZZ_IMPORT_REPORT_CSV,
    SZZ_IMPORT_REPORT_JSON,
)

logger = get_logger(__name__)

# ---- 审计状态 ----
STATUS_APPLIED = "APPLIED"            # 实际写入
STATUS_WOULD_WRITE = "WOULD_WRITE"    # dry-run 计划写入
STATUS_SKIPPED = "SKIPPED"
STATUS_ERROR = "ERROR"

# ---- 审计原因 ----
REASON_REJECT = "REJECT"
REASON_UNCERTAIN = "UNCERTAIN"
REASON_UNREVIEWED = "UNREVIEWED"
REASON_PROTECTED_MANUAL = "PROTECTED_MANUAL"
REASON_PROTECTED_DATASET = "PROTECTED_DATASET"
REASON_ALREADY_SZZ = "ALREADY_SZZ"
REASON_LABEL_CONFLICT = "LABEL_CONFLICT"
REASON_NOT_FOUND = "COMMIT_NOT_FOUND"
REASON_DELETED = "COMMIT_DELETED"
REASON_INVALID_RESULT = "INVALID_REVIEW_RESULT"
REASON_INVALID_ID = "INVALID_COMMIT_ID"
REASON_STATE_CHANGED = "STATE_CHANGED_BEFORE_APPLY"
REASON_GUARD_REJECTED = "UPDATE_GUARD_REJECTED"


@dataclass
class ImportPlan:
    review_file: str
    total_rows: int = 0
    # review_result 原始分类计数
    count_accept: int = 0
    count_reject: int = 0
    count_uncertain: int = 0
    count_unreviewed: int = 0
    count_invalid: int = 0
    # 分类明细
    actionable: List[dict] = field(default_factory=list)
    skipped_reject: List[dict] = field(default_factory=list)
    skipped_uncertain: List[dict] = field(default_factory=list)
    skipped_unreviewed: List[dict] = field(default_factory=list)
    skipped_protected: List[dict] = field(default_factory=list)
    skipped_already_szz: List[dict] = field(default_factory=list)
    skipped_conflict: List[dict] = field(default_factory=list)
    errors: List[dict] = field(default_factory=list)
    applied: List[dict] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "review_file": self.review_file,
            "total_rows": self.total_rows,
            "accept_count": self.count_accept,
            "reject_count": self.count_reject,
            "uncertain_count": self.count_uncertain,
            "unreviewed_count": self.count_unreviewed,
            "invalid_count": self.count_invalid,
            "would_write_szz_positive": len(self.actionable),
            # 因“已有标签”而跳过：已有 SZZ + 其它非空标签冲突
            "skipped_existing_label": (
                len(self.skipped_already_szz) + len(self.skipped_conflict)
            ),
            "skip_reject": len(self.skipped_reject),
            "skip_uncertain": len(self.skipped_uncertain),
            "skip_unreviewed": len(self.skipped_unreviewed),
            "skip_protected_manual_dataset": len(self.skipped_protected),
            "skip_already_szz": len(self.skipped_already_szz),
            "skip_label_conflict": len(self.skipped_conflict),
            "errors": len(self.errors),
            "applied": len(self.applied),
        }


@dataclass
class AuditRecord:
    commit_id: str
    commit_hash: str
    review_result: str
    old_defect_label: str
    old_label_source: str
    new_defect_label: str
    new_label_source: str
    status: str
    reason: str

    def as_row(self) -> dict:
        return {
            "commit_id": self.commit_id,
            "commit_hash": self.commit_hash,
            "review_result": self.review_result,
            "old_defect_label": self.old_defect_label,
            "old_label_source": self.old_label_source,
            "new_defect_label": self.new_defect_label,
            "new_label_source": self.new_label_source,
            "status": self.status,
            "reason": self.reason,
        }


AUDIT_FIELDS = [
    "commit_id", "commit_hash", "review_result",
    "old_defect_label", "old_label_source",
    "new_defect_label", "new_label_source",
    "status", "reason",
]


def merge_plans(plans: List[ImportPlan], review_file: str = "<merged>") -> ImportPlan:
    """合并多个审核文件的计划（多项目导入）。

    去重规则：actionable / 各 skipped 列表按 (inducing_commit_id, review_result)
    去重，同一 commit 在多个文件中重复出现时只保留第一条；
    errors 全部保留（文件级错误各自独立）。
    """
    merged = ImportPlan(review_file=review_file)

    def _key(item: dict) -> tuple:
        return (
            str(item.get("inducing_commit_id", "")).strip(),
            str(item.get("review_result", "")).strip().upper(),
        )

    seen: set = set()
    for plan in plans:
        merged.total_rows += plan.total_rows
        merged.count_accept += plan.count_accept
        merged.count_reject += plan.count_reject
        merged.count_uncertain += plan.count_uncertain
        merged.count_unreviewed += plan.count_unreviewed
        merged.count_invalid += plan.count_invalid
        for attr in (
            "actionable", "skipped_reject", "skipped_uncertain",
            "skipped_unreviewed", "skipped_protected",
            "skipped_already_szz", "skipped_conflict",
        ):
            for item in getattr(plan, attr):
                k = (attr, _key(item))
                if k in seen:
                    continue
                seen.add(k)
                getattr(merged, attr).append(item)
        merged.errors.extend(plan.errors)
    return merged


def load_review_rows(path) -> List[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _label_text(value) -> str:
    return "" if value is None else str(int(value))


def _source_text(value) -> str:
    return (value or "").strip()


def _fetch_commit(conn, commit_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, commit_hash, defect_label, label_source, is_deleted "
            "FROM commit_info WHERE id = %s",
            (commit_id,),
        )
        return cur.fetchone()


def _brief(idx, row, db_row=None):
    """统一的审核行摘要，携带审核结果与写入前旧值。"""
    return {
        "csv_line": idx,
        "inducing_commit_id": (row.get("inducing_commit_id") or "").strip(),
        "commit_hash": row.get("commit_hash", ""),
        "review_result": (row.get("review_result") or "").strip().upper(),
        "old_defect_label": (
            "" if db_row is None else _label_text(db_row.get("defect_label"))
        ),
        "old_label_source": (
            "" if db_row is None else _source_text(db_row.get("label_source"))
        ),
        "confidence": row.get("confidence", ""),
    }


def build_import_plan(conn, review_path) -> ImportPlan:
    """只读检查每条审核行并分类，不写库。

    对每一行（含 REJECT / UNCERTAIN / 未审核）都读取当前 DB 标签，
    以便审计报告完整记录 old_* 值；读取操作本身不修改任何数据。
    """
    rows = load_review_rows(review_path)
    plan = ImportPlan(review_file=str(review_path), total_rows=len(rows))

    for idx, row in enumerate(rows, start=2):  # 2 = CSV 首行数据（含表头偏移）
        result = (row.get("review_result") or "").strip().upper()

        if result == REVIEW_REJECT:
            plan.count_reject += 1
            plan.skipped_reject.append(_brief(idx, row, _safe_fetch(conn, row)))
            continue
        if result == REVIEW_UNCERTAIN:
            plan.count_uncertain += 1
            plan.skipped_uncertain.append(_brief(idx, row, _safe_fetch(conn, row)))
            continue
        if not result:
            plan.count_unreviewed += 1
            plan.skipped_unreviewed.append(_brief(idx, row, _safe_fetch(conn, row)))
            continue
        if result != REVIEW_ACCEPT:
            plan.count_invalid += 1
            plan.errors.append({
                **_brief(idx, row), "status": STATUS_ERROR,
                "reason": f"{REASON_INVALID_RESULT}: {result!r}",
            })
            continue

        plan.count_accept += 1
        brief = _brief(idx, row)
        try:
            commit_id = int(brief["inducing_commit_id"])
        except (TypeError, ValueError):
            plan.errors.append({
                **brief, "status": STATUS_ERROR, "reason": REASON_INVALID_ID,
            })
            continue

        db_row = _fetch_commit(conn, commit_id)
        brief = _brief(idx, row, db_row)
        if not db_row:
            plan.errors.append({**brief, "status": STATUS_ERROR,
                                "reason": REASON_NOT_FOUND})
            continue
        if int(db_row.get("is_deleted") or 0) == 1:
            plan.errors.append({**brief, "status": STATUS_ERROR,
                                "reason": REASON_DELETED})
            continue

        source = _source_text(db_row.get("label_source"))
        label = db_row.get("defect_label")
        if source in PROTECTED_SOURCES:
            reason = (REASON_PROTECTED_MANUAL if source == "MANUAL"
                      else REASON_PROTECTED_DATASET)
            plan.skipped_protected.append({**brief, "reason": reason})
            continue
        if source == LABEL_SOURCE_SZZ and label == 1:
            plan.skipped_already_szz.append(
                {**brief, "reason": REASON_ALREADY_SZZ}
            )
            continue
        if label is not None:
            # 已有非保护、非 SZZ 标签（例如 defect_label=0 / NULL source）
            plan.skipped_conflict.append({**brief, "reason": REASON_LABEL_CONFLICT})
            continue
        plan.actionable.append({**brief, "reason": ""})

    return plan


def _safe_fetch(conn, row):
    """为 REJECT / UNCERTAIN / 未审核行读取旧标签（只读，失败不阻断分类）。"""
    raw = (row.get("inducing_commit_id") or "").strip()
    try:
        return _fetch_commit(conn, int(raw))
    except (TypeError, ValueError):
        return None


def apply_import_plan(conn, plan: ImportPlan, audit_path=None) -> ImportPlan:
    """执行写入：仅 actionable 行。

    每条记录在独立事务中：先重新 SELECT 校验当前状态（存在/未删除/NULL/
    source 未被其他流程改动），再执行带 IS NULL 守卫的 UPDATE；
    任何一步失败只回滚该条，其他行继续。
    """
    audit_rows = []
    for item in plan.actionable:
        commit_id = int(item["inducing_commit_id"])
        fresh = None
        try:
            with conn.cursor() as cur:
                # --apply 前的再次校验（要求 9）
                cur.execute(
                    "SELECT id, defect_label, label_source, is_deleted "
                    "FROM commit_info WHERE id = %s FOR UPDATE",
                    (commit_id,),
                )
                fresh = cur.fetchone()
                if not fresh or int(fresh.get("is_deleted") or 0) == 1:
                    raise _GuardSkip(REASON_NOT_FOUND if not fresh else REASON_DELETED)
                fresh_source = _source_text(fresh.get("label_source"))
                fresh_label = fresh.get("defect_label")
                if fresh_source in PROTECTED_SOURCES:
                    raise _GuardSkip(
                        REASON_PROTECTED_MANUAL if fresh_source == "MANUAL"
                        else REASON_PROTECTED_DATASET
                    )
                if fresh_source == LABEL_SOURCE_SZZ and fresh_label == 1:
                    raise _GuardSkip(REASON_ALREADY_SZZ)
                if fresh_label is not None:
                    raise _GuardSkip(REASON_STATE_CHANGED)

                cur.execute(
                    "UPDATE commit_info "
                    "SET defect_label = 1, label_source = %s, update_time = NOW() "
                    "WHERE id = %s AND is_deleted = 0 AND defect_label IS NULL "
                    "AND (label_source IS NULL OR label_source NOT IN ('MANUAL','DATASET'))",
                    (LABEL_SOURCE_SZZ, commit_id),
                )
                affected = cur.rowcount
                if affected != 1:
                    # 并发状态变化：守卫拦截
                    raise _GuardSkip(REASON_GUARD_REJECTED)
            conn.commit()
        except _GuardSkip as skip:
            conn.rollback()
            plan.errors.append({
                **item,
                "old_defect_label": (
                    _label_text(fresh.get("defect_label")) if fresh else ""
                ),
                "old_label_source": (
                    _source_text(fresh.get("label_source")) if fresh
                    else item.get("old_label_source", "")
                ),
                "status": STATUS_ERROR, "reason": str(skip),
            })
            continue
        except Exception as e:  # noqa: BLE001 - 单条异常不得破坏整批
            conn.rollback()
            plan.errors.append({
                **item, "status": STATUS_ERROR,
                "reason": f"{type(e).__name__}: {str(e)[-200:]}",
            })
            logger.exception("SZZ import failed id=%s", commit_id)
            continue

        applied = {
            "commit_id": commit_id,
            "commit_hash": item["commit_hash"],
            "review_result": REVIEW_ACCEPT,
            "old_defect_label": "",
            "old_label_source": "",
            "new_defect_label": "1",
            "new_label_source": LABEL_SOURCE_SZZ,
            "status": STATUS_APPLIED,
            "reason": "",
            "applied_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        plan.applied.append(applied)
        audit_rows.append(applied)
        logger.info(
            "[SZZ LABEL WRITE] id=%s hash=%s -> defect_label=1 label_source=SZZ",
            commit_id, item["commit_hash"],
        )

    if audit_path is not None:
        # 兼容旧调用：仅写 applied 明细
        audit_path = Path(audit_path)
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        with open(audit_path, "w", encoding="utf-8") as fh:
            json.dump({
                "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "review_file": plan.review_file,
                "summary": plan.summary(),
                "applied_rows": audit_rows,
                "protected_sources": sorted(PROTECTED_SOURCES),
            }, fh, ensure_ascii=False, indent=2)
    return plan


class _GuardSkip(Exception):
    """apply 时二次校验未通过：跳过该条（不是程序错误）。"""


# ---------------------------------------------------------------
# 全行审计记录
# ---------------------------------------------------------------

def _record(item, status, reason, *, new_label="", new_source="",
            review_result=None) -> AuditRecord:
    return AuditRecord(
        commit_id=str(item.get("inducing_commit_id", "")),
        commit_hash=item.get("commit_hash", ""),
        review_result=review_result if review_result is not None
        else item.get("review_result", ""),
        old_defect_label=item.get("old_defect_label", ""),
        old_label_source=item.get("old_label_source", ""),
        new_defect_label=new_label,
        new_label_source=new_source,
        status=status,
        reason=reason,
    )


def build_audit_records(plan: ImportPlan, mode: str) -> List[AuditRecord]:
    """把计划/执行结果展开为逐行审计记录（所有审核行都保留）。"""
    records: List[AuditRecord] = []

    applied_ids = {str(a["commit_id"]) for a in plan.applied}

    for item in plan.actionable:
        cid = str(item["inducing_commit_id"])
        if mode == "dry-run":
            records.append(_record(
                item, STATUS_WOULD_WRITE, "",
                new_label="1", new_source=LABEL_SOURCE_SZZ,
                review_result=REVIEW_ACCEPT,
            ))
        elif cid in applied_ids:
            rec = next(a for a in plan.applied if str(a["commit_id"]) == cid)
            records.append(AuditRecord(
                commit_id=cid, commit_hash=rec["commit_hash"],
                review_result=REVIEW_ACCEPT,
                old_defect_label="", old_label_source="",
                new_defect_label="1", new_label_source=LABEL_SOURCE_SZZ,
                status=STATUS_APPLIED, reason="",
            ))
        # apply 模式下 actionable 但未进 applied 的行会出现在 errors 中

    for items, reason, result in (
        (plan.skipped_reject, REASON_REJECT, REVIEW_REJECT),
        (plan.skipped_uncertain, REASON_UNCERTAIN, REVIEW_UNCERTAIN),
        (plan.skipped_unreviewed, REASON_UNREVIEWED, ""),
    ):
        for item in items:
            records.append(_record(item, STATUS_SKIPPED, reason,
                                   review_result=result))
    for item in plan.skipped_protected:
        records.append(_record(item, STATUS_SKIPPED,
                               item.get("reason", "PROTECTED"),
                               review_result=REVIEW_ACCEPT))
    for item in plan.skipped_already_szz:
        records.append(_record(item, STATUS_SKIPPED, REASON_ALREADY_SZZ,
                               review_result=REVIEW_ACCEPT))
    for item in plan.skipped_conflict:
        records.append(_record(item, STATUS_SKIPPED, REASON_LABEL_CONFLICT,
                               review_result=REVIEW_ACCEPT))
    for item in plan.errors:
        records.append(AuditRecord(
            commit_id=str(item.get("inducing_commit_id", "")),
            commit_hash=item.get("commit_hash", ""),
            review_result=item.get("review_result", ""),
            old_defect_label=item.get("old_defect_label", ""),
            old_label_source=item.get("old_label_source", ""),
            new_defect_label="", new_label_source="",
            status=item.get("status", STATUS_ERROR),
            reason=item.get("reason", ""),
        ))

    records.sort(key=lambda r: (r.commit_id, r.status))
    return records


# ---------------------------------------------------------------
# 标签分布审计（全表，未删除）
# ---------------------------------------------------------------

def label_distribution(conn) -> dict:
    """返回 defect_label 0/1/NULL 与 label_source 各来源数量。"""
    dist = {
        "defect_label_0": 0, "defect_label_1": 0, "defect_label_null": 0,
        "label_source_MANUAL": 0, "label_source_DATASET": 0,
        "label_source_SZZ": 0, "label_source_null": 0,
        "total": 0,
    }
    with conn.cursor() as cur:
        cur.execute(
            "SELECT defect_label, label_source, COUNT(*) AS c "
            "FROM commit_info WHERE is_deleted = 0 GROUP BY defect_label, label_source"
        )
        for row in cur.fetchall():
            n = int(row["c"])
            dist["total"] += n
            label = row.get("defect_label")
            source = _source_text(row.get("label_source"))
            if label is None:
                dist["defect_label_null"] += n
            elif int(label) == 1:
                dist["defect_label_1"] += n
            else:
                dist["defect_label_0"] += n
            if source == "MANUAL":
                dist["label_source_MANUAL"] += n
            elif source == "DATASET":
                dist["label_source_DATASET"] += n
            elif source == "SZZ":
                dist["label_source_SZZ"] += n
            else:
                dist["label_source_null"] += n
    return dist


def write_import_reports(plan: ImportPlan, *, mode: str,
                         label_before: Optional[dict],
                         label_after: Optional[dict],
                         json_path=SZZ_IMPORT_REPORT_JSON,
                         csv_path=SZZ_IMPORT_REPORT_CSV) -> dict:
    """生成固定路径的 JSON + CSV 审计报告。"""
    records = build_audit_records(plan, mode)
    status_count: Dict[str, int] = {}
    for rec in records:
        status_count[rec.status] = status_count.get(rec.status, 0) + 1

    payload = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "review_file": plan.review_file,
        "summary": plan.summary(),
        "status_count": status_count,
        "label_distribution_before": label_before,
        "label_distribution_after": label_after,
        "protected_sources": sorted(PROTECTED_SOURCES),
        "records": [r.as_row() for r in records],
    }

    json_path = Path(json_path)
    csv_path = Path(csv_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=AUDIT_FIELDS,
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(r.as_row() for r in records)

    paths = {"json": str(json_path), "csv": str(csv_path)}
    logger.info("SZZ import reports written: %s", paths)
    return paths
