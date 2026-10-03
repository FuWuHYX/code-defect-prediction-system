"""SZZ Web 化存储层：项目级产物目录、候选/证据读取、审核决策持久化、标签写回。

与 CLI 三段式（run_szz.py → enrich_szz_review.py → import_szz_review.py）等价，
区别仅在于产物按项目隔离（``results/szz/web/project_<id>/``）、审核状态持久化到
MySQL（``szz_review_decision`` 表，替代原引擎本地 JSON）、标签写回为参数化 SQL
直接操作：

    persist_run()      对应第①段（pipeline.run_szz + exporter.export_all）
    load_candidates()  读取候选 + 逐行 blame 证据 + 已保存的审核决策
    save_decisions()   对应第②段审核工作文件（决策写入 szz_review_decision 表）
    apply_decisions()  对应第③段（ACCEPT → defect_label=1 / label_source='SZZ'）

写库安全约束与 review_import.apply_import_plan 完全一致：
    - 仅 ACCEPT 且当前 defect_label IS NULL 的提交可写；
    - MANUAL / DATASET 真实标签绝不覆盖；
    - UPDATE 带 project_id / is_deleted / IS NULL / 保护来源 守卫，
      逐条提交，单条失败只回滚该条。
"""

import csv
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.szz.exporter import export_all
from app.szz.pipeline import SzzResult
from app.szz.szz_config import (
    LABEL_SOURCE_SZZ,
    PROTECTED_SOURCES,
    RESULTS_DIR,
    REVIEW_ACCEPT,
    REVIEW_REJECT,
)

logger = get_logger(__name__)

WEB_ROOT = RESULTS_DIR / "szz" / "web"
LAST_RUN_FILE = "last_run.json"
HISTORY_FILE = "run_history.json"

# 审核决策表（替代原项目目录下的 review_decisions.json，避免引擎目录清理/迁移丢进度）
DECISIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS szz_review_decision (
    id           BIGINT PRIMARY KEY AUTO_INCREMENT,
    project_id   BIGINT       NOT NULL,
    commit_id    BIGINT       NOT NULL,
    decision     VARCHAR(16)  NOT NULL COMMENT 'ACCEPT/REJECT',
    note         VARCHAR(500) DEFAULT NULL,
    commit_hash  VARCHAR(64)  DEFAULT NULL,
    updated_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
                 ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_szz_decision (project_id, commit_id),
    INDEX idx_szz_decision_project (project_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='SZZ 审核决策'
"""

MAX_EVIDENCE_PER_CANDIDATE = 20
# 前端可调证据展示条数的上限（防止一次拉取过大）
EVIDENCE_LIMIT_CEILING = 200
# 候选分页：默认页大小与单页上限（pageSize<=0 一律收敛为默认值，不再全量返回）
DEFAULT_PAGE_SIZE = 20
PAGE_SIZE_CEILING = 200
# 运行历史最多保留条数
RUN_HISTORY_LIMIT = 10
# label_stats 全表 GROUP BY 的进程内 TTL（秒）；写回后主动失效
STATS_CACHE_TTL_SECONDS = 30

_stats_cache: Dict[Optional[int], Tuple[float, dict]] = {}
_stats_lock = threading.Lock()

# 写回跳过/错误原因（与 review_import 的审计口径保持一致）
REASON_PROTECTED = "PROTECTED_LABEL_SOURCE"
REASON_ALREADY_SZZ = "ALREADY_SZZ"
REASON_LABEL_CONFLICT = "LABEL_CONFLICT"
REASON_NOT_IN_CANDIDATES = "NOT_IN_CANDIDATES"
REASON_NOT_FOUND = "COMMIT_NOT_FOUND"
REASON_GUARD_REJECTED = "UPDATE_GUARD_REJECTED"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def project_dir(project_id: int) -> Path:
    return WEB_ROOT / f"project_{int(project_id)}"


def artifact_paths(project_id: int) -> Dict[str, Path]:
    base = project_dir(project_id)
    return {
        "bugfix_csv": base / "szz_bugfix_candidates.csv",
        "bugfix_json": base / "szz_bugfix_candidates.json",
        "candidates_csv": base / "szz_inducing_candidates.csv",
        "evidence_csv": base / "szz_evidence.csv",
        "review_csv": base / "szz_review.csv",
        "report_json": base / "szz_report.json",
    }


def last_run_path(project_id: int) -> Path:
    return project_dir(project_id) / LAST_RUN_FILE


def history_path(project_id: int) -> Path:
    return project_dir(project_id) / HISTORY_FILE


# ---------------------------------------------------------------
# 第①段：运行产物落盘（项目级隔离）
# ---------------------------------------------------------------

def persist_run(project_id: int, result: SzzResult, params: dict,
                task_id: Optional[str] = None) -> dict:
    """把本次 SZZ 结果导出到项目目录，并保留历史审核决策/驳回记忆。"""
    paths = artifact_paths(project_id)
    export_all(result, **paths)

    # 历史决策（含驳回记忆）只保留仍在候选集合内的提交；新候选无决策
    _prune_decisions(project_id,
                     [int(c["inducing_commit_id"]) for c in result.candidates])

    meta = {
        "projectId": project_id,
        "generatedAt": _now(),
        "params": params,
        "taskId": task_id,
        "report": _report_summary(result.report),
    }
    p = last_run_path(project_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)

    _append_run_history(project_id, meta, result.report)
    return meta


def load_run_history(project_id: int,
                     limit: int = RUN_HISTORY_LIMIT) -> List[dict]:
    """读取最近 N 次运行历史（新→旧）；文件损坏按空历史处理。"""
    p = history_path(project_id)
    if not p.exists():
        return []
    try:
        with open(p, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        rows = payload.get("runs", []) if isinstance(payload, dict) else []
        return [r for r in rows if isinstance(r, dict)][: max(1, int(limit))]
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("szz run history unreadable: %s (%s)", p, e)
        return []


def _append_run_history(project_id: int, meta: dict, report: dict) -> None:
    """追加一条运行历史（参数 / 候选数 / 耗时 / 缺证据数），最多保留 N 条。"""
    entry = {
        "taskId": meta.get("taskId"),
        "generatedAt": meta.get("generatedAt"),
        "params": meta.get("params", {}),
        "candidateCount": report.get("exported_candidates", 0),
        "confidenceDistribution": report.get("confidence_distribution", {}),
        "bugfixCandidateCount": report.get("bugfix_candidate_count", 0),
        "processedFixCommitCount": report.get("processed_fix_commit_count", 0),
        "dbMissingEvidence": report.get("db_missing_evidence", 0),
        "runtimeSeconds": report.get("runtime_seconds", 0),
    }
    rows = load_run_history(project_id, limit=RUN_HISTORY_LIMIT * 2)
    rows.insert(0, entry)
    rows = rows[:RUN_HISTORY_LIMIT]
    p = history_path(project_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"updatedAt": _now(), "runs": rows}, fh,
                  ensure_ascii=False, indent=2)
    tmp.replace(p)


def _report_summary(report: dict) -> dict:
    """任务/列表响应里只带统计摘要，完整报告见 szz_report.json。"""
    keys = (
        "commit_total", "bugfix_candidate_count", "processed_fix_commit_count",
        "failed_fix_commits", "deleted_code_lines_analyzed",
        "blame_success_count", "blame_failure_count",
        "unique_inducing_candidates", "exported_candidates",
        "confidence_distribution", "existing_label_conflicts",
        "existing_positive_consistent", "unlabeled_inducing_candidates",
        "db_missing_evidence", "error_count", "runtime_seconds", "filters",
        "bszz",
    )
    return {k: report.get(k) for k in keys}


# ---------------------------------------------------------------
# 第②段：候选 / 证据 / 决策读取
# ---------------------------------------------------------------

def _read_csv(path: Path) -> List[dict]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_run_meta(project_id: int) -> Optional[dict]:
    p = last_run_path(project_id)
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _ensure_decisions_table(cur) -> None:
    """确保审核决策表存在（幂等 DDL，避免依赖手工迁移）。"""
    cur.execute(DECISIONS_TABLE_SQL)


def load_decisions(project_id: int) -> Dict[str, dict]:
    """从数据库读取项目审核决策（键为 commit_id 字符串，口径与旧 JSON 一致）。"""
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            _ensure_decisions_table(cur)
            cur.execute(
                "SELECT commit_id, decision, note, commit_hash, updated_at "
                "FROM szz_review_decision WHERE project_id = %s",
                (project_id,),
            )
            rows = cur.fetchall()
        out: Dict[str, dict] = {}
        for r in rows:
            updated = r.get("updated_at")
            out[str(r["commit_id"])] = {
                "decision": r.get("decision") or "",
                "note": r.get("note") or "",
                "commitHash": r.get("commit_hash") or "",
                "updatedAt": updated.strftime("%Y-%m-%d %H:%M:%S")
                    if hasattr(updated, "strftime") else (str(updated) if updated else ""),
            }
        return out
    except Exception as e:  # noqa: BLE001 - DB 不可达时降级为空，不阻断读取
        logger.warning("szz decisions load failed project=%s (%s)", project_id, e)
        return {}
    finally:
        conn.close()


def _prune_decisions(project_id: int, valid_ids: List[int]) -> None:
    """删除已不在候选集合内的历史决策，但保护「已 ACCEPT 尚未写回」的决策。

    重跑 SZZ 时若改了 limit/minConfidence/since 等参数，新候选集合可能变小，
    上一轮已 ACCEPT 但还没 apply 写库（defect_label 仍为 NULL）的提交不应被
    静默删除，否则人工审核进度丢失。这类决策予以保留，待其重新进入候选集合后
    仍可继续写回；其余失效决策照常清理。
    """
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            _ensure_decisions_table(cur)
            # 先统计被保护的「未写回 ACCEPT」决策数量，便于审计与排查
            if valid_ids:
                placeholders = ",".join(["%s"] * len(valid_ids))
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM szz_review_decision d "
                    "LEFT JOIN commit_info c ON c.id = d.commit_id "
                    "WHERE d.project_id = %s AND d.commit_id NOT IN "
                    f"({placeholders}) AND d.decision = %s "
                    "AND c.id IS NOT NULL AND c.defect_label IS NULL",
                    (project_id, *valid_ids, REVIEW_ACCEPT),
                )
                kept = (cur.fetchone() or {}).get("cnt", 0)
                cur.execute(
                    f"DELETE d FROM szz_review_decision d "
                    f"LEFT JOIN commit_info c ON c.id = d.commit_id "
                    f"WHERE d.project_id = %s "
                    f"AND d.commit_id NOT IN ({placeholders}) "
                    f"AND NOT (d.decision = %s AND c.id IS NOT NULL "
                    f"AND c.defect_label IS NULL)",
                    (project_id, *valid_ids, REVIEW_ACCEPT),
                )
            else:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM szz_review_decision d "
                    "LEFT JOIN commit_info c ON c.id = d.commit_id "
                    "WHERE d.project_id = %s AND d.decision = %s "
                    "AND c.id IS NOT NULL AND c.defect_label IS NULL",
                    (project_id, REVIEW_ACCEPT),
                )
                kept = (cur.fetchone() or {}).get("cnt", 0)
                cur.execute(
                    "DELETE d FROM szz_review_decision d "
                    "LEFT JOIN commit_info c ON c.id = d.commit_id "
                    "WHERE d.project_id = %s "
                    "AND NOT (d.decision = %s AND c.id IS NOT NULL "
                    "AND c.defect_label IS NULL)",
                    (project_id, REVIEW_ACCEPT),
                )
        conn.commit()
        if kept:
            logger.info(
                "szz decisions pruned project=%s kept_unwritten_accept=%s",
                project_id, kept,
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("szz decisions prune failed project=%s (%s)", project_id, e)
    finally:
        conn.close()


def save_decisions(project_id: int, items: List[dict]) -> Dict[str, dict]:
    """合并保存审核决策到数据库。items: [{commitId, decision, note}]。

    仅接受当前候选集合内的提交，返回保存后的全量决策。
    """
    valid = {
        str(row.get("inducing_commit_id")): row
        for row in _read_csv(artifact_paths(project_id)["candidates_csv"])
    }
    conn = connect_db()
    try:
        with conn.cursor() as cur:
            _ensure_decisions_table(cur)
            for item in items:
                cid = str(int(item["commitId"]))
                if cid not in valid:
                    raise ValueError(f"{REASON_NOT_IN_CANDIDATES}: commitId={cid}")
                decision = str(item.get("decision") or "").strip().upper()
                if decision not in (REVIEW_ACCEPT, REVIEW_REJECT):
                    raise ValueError(f"INVALID_DECISION: {decision!r}")
                cur.execute(
                    "INSERT INTO szz_review_decision "
                    "(project_id, commit_id, decision, note, commit_hash) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE decision = VALUES(decision), "
                    "note = VALUES(note), commit_hash = VALUES(commit_hash)",
                    (project_id, int(cid), decision,
                     str(item.get("note") or "").strip()[:500],
                     valid[cid].get("inducing_commit_hash", "")),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return load_decisions(project_id)


def load_candidates(
    project_id: int,
    *,
    confidence: str = "ALL",
    decision: str = "ALL",
    keyword: str = "",
    evidence_limit: int = MAX_EVIDENCE_PER_CANDIDATE,
    page: int = 1,
    page_size: int = 0,
) -> Optional[dict]:
    """读取最近一次 SZZ 候选 + 证据 + 决策；从未运行返回 None。

    page_size <= 0 收敛为默认页大小（DEFAULT_PAGE_SIZE），并统一截断到
    [1, PAGE_SIZE_CEILING]，避免「0=不分页」导致大候选集一次全量返回；
    evidence_limit 会被截断到 [1, EVIDENCE_LIMIT_CEILING]，避免逐行证据一次拉取过大。
    """
    meta = load_run_meta(project_id)
    if meta is None:
        return None
    evidence_limit = min(max(1, int(evidence_limit)), EVIDENCE_LIMIT_CEILING)
    page = max(1, int(page))
    page_size = int(page_size)
    if page_size <= 0:
        page_size = DEFAULT_PAGE_SIZE
    page_size = min(page_size, PAGE_SIZE_CEILING)

    candidates = _read_csv(artifact_paths(project_id)["candidates_csv"])
    evidence_rows = _read_csv(artifact_paths(project_id)["evidence_csv"])
    decisions = load_decisions(project_id)

    evidence_map: Dict[str, List[dict]] = {}
    for row in evidence_rows:
        if str(row.get("db_commit_missing", "")).lower() in ("true", "1"):
            continue
        evidence_map.setdefault(row.get("inducing_commit_hash", ""), []).append(row)

    kw = (keyword or "").strip().lower()
    out: List[dict] = []
    for row in candidates:
        cid = str(row.get("inducing_commit_id"))
        saved = decisions.get(cid, {})
        saved_decision = saved.get("decision", "")
        if confidence != "ALL" and row.get("confidence") != confidence:
            continue
        if decision == "ACCEPT" and saved_decision != REVIEW_ACCEPT:
            continue
        if decision == "REJECT" and saved_decision != REVIEW_REJECT:
            continue
        if decision == "UNREVIEWED" and saved_decision:
            continue
        if kw and kw not in (
            f"{row.get('inducing_commit_hash', '')} "
            f"{row.get('inducing_commit_message', '')}"
        ).lower():
            continue

        evs = evidence_map.get(row.get("inducing_commit_hash", ""), [])
        out.append({
            "inducingCommitId": _to_int(row.get("inducing_commit_id")),
            "inducingCommitHash": row.get("inducing_commit_hash", ""),
            "inducingCommitTime": row.get("inducing_commit_time", ""),
            "inducingCommitMessage": row.get("inducing_commit_message", ""),
            "fixCommitCount": _to_int(row.get("fix_commit_count")),
            "fixCommitHashes": [
                h for h in (row.get("fix_commit_hashes", "").split(";")) if h
            ],
            "evidenceCount": _to_int(row.get("evidence_count")),
            "affectedFiles": _to_int(row.get("affected_files")),
            "confidence": row.get("confidence", ""),
            "currentDefectLabel": _to_int_or_none(row.get("current_defect_label")),
            "currentLabelSource": row.get("current_label_source", ""),
            "decision": saved_decision,
            "note": saved.get("note", ""),
            "updatedAt": saved.get("updatedAt", ""),
            "evidence": [_evidence_payload(e) for e in evs[:evidence_limit]],
            "evidenceTotal": len(evs),
        })

    total = len(out)
    start = (page - 1) * page_size
    paged = out[start:start + page_size]

    return {
        "projectId": project_id,
        "generatedAt": meta.get("generatedAt"),
        "params": meta.get("params", {}),
        "taskId": meta.get("taskId"),
        "total": total,
        "page": page,
        "pageSize": page_size,
        "evidenceLimit": evidence_limit,
        "confidenceDistribution": meta.get("report", {}).get(
            "confidence_distribution", {}),
        "report": meta.get("report", {}),
        "candidates": paged,
    }


def _evidence_payload(row: dict) -> dict:
    return {
        "fixCommitHash": row.get("fix_commit_hash", ""),
        "filePath": row.get("file_path", ""),
        "lineNumberParent": _to_int(row.get("line_number_parent")),
        "lineContent": row.get("line_content", ""),
        "fixFilePath": row.get("fix_file_path", ""),
        "fixHunk": row.get("fix_hunk", ""),
        "blameAuthor": row.get("blame_author", ""),
        "blameTime": row.get("blame_time", ""),
        "lineType": row.get("line_type", ""),
        "confidence": row.get("confidence", ""),
        "reason": row.get("reason", ""),
    }


# ---------------------------------------------------------------
# 第③段：审核写回
# ---------------------------------------------------------------

def classify_decisions(conn, project_id: int, items: List[dict]) -> dict:
    """按当前 DB 状态对决策分类（dry-run 与 apply 共用），不做任何写入。"""
    accepted = [i for i in items if i["decision"] == REVIEW_ACCEPT]
    rejected = [i for i in items if i["decision"] == REVIEW_REJECT]

    writable: List[dict] = []
    skipped: List[dict] = []
    errors: List[dict] = []

    # 去重保序（同批重复 ACCEPT 只判定一次）
    unique_ids: List[int] = []
    seen = set()
    for item in accepted:
        cid = int(item["commitId"])
        if cid not in seen:
            seen.add(cid)
            unique_ids.append(cid)

    rows_by_id: Dict[int, dict] = {}
    if unique_ids:
        with conn.cursor() as cur:
            # 批量 IN 查询，避免对每个 ACCEPT 单条 SELECT
            placeholders = ",".join(["%s"] * len(unique_ids))
            cur.execute(
                "SELECT id, project_id, defect_label, label_source, "
                "is_deleted, commit_hash FROM commit_info "
                f"WHERE id IN ({placeholders})",
                tuple(unique_ids),
            )
            for row in cur.fetchall():
                rows_by_id[int(row["id"])] = row

    for cid in unique_ids:
        row = rows_by_id.get(cid)
        if not row or int(row.get("is_deleted") or 0) == 1:
            errors.append({"commitId": cid, "reason": REASON_NOT_FOUND})
            continue
        if int(row.get("project_id") or 0) != int(project_id):
            errors.append({"commitId": cid, "reason": REASON_NOT_IN_CANDIDATES})
            continue
        source = (row.get("label_source") or "").strip()
        label = row.get("defect_label")
        entry = {"commitId": cid, "commitHash": row.get("commit_hash", "")}
        if source in PROTECTED_SOURCES:
            skipped.append({**entry, "reason": f"{REASON_PROTECTED}:{source}"})
        elif source == LABEL_SOURCE_SZZ and label == 1:
            skipped.append({**entry, "reason": REASON_ALREADY_SZZ})
        elif label is not None:
            skipped.append({**entry, "reason": REASON_LABEL_CONFLICT})
        else:
            writable.append(entry)

    return {
        "accepted": len(accepted),
        "rejected": len(rejected),
        "wouldWrite": len(writable),
        "writable": writable,
        "skipped": skipped,
        "errors": errors,
    }


def apply_decisions(conn, project_id: int, items: List[dict]) -> dict:
    """保存决策并把 ACCEPT 候选写回 defect_label=1 / label_source='SZZ'。

    每条记录独立事务 + 守卫 UPDATE；返回实际写入与跳过明细。
    """
    save_decisions(project_id, items)
    plan = classify_decisions(conn, project_id, items)

    applied: List[dict] = []
    guard_errors: List[dict] = []
    for entry in plan["writable"]:
        cid = entry["commitId"]
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE commit_info SET defect_label = 1, "
                    "label_source = %s, update_time = NOW() "
                    "WHERE id = %s AND project_id = %s AND is_deleted = 0 "
                    "AND defect_label IS NULL "
                    "AND (label_source IS NULL OR label_source NOT IN ('MANUAL','DATASET'))",
                    (LABEL_SOURCE_SZZ, cid, project_id),
                )
                if cur.rowcount != 1:
                    raise _GuardReject(REASON_GUARD_REJECTED)
            conn.commit()
        except _GuardReject:
            conn.rollback()
            guard_errors.append({"commitId": cid, "reason": REASON_GUARD_REJECTED})
            continue
        except Exception as e:  # noqa: BLE001 - 单条失败不破坏整批
            conn.rollback()
            logger.exception("SZZ label write failed id=%s", cid)
            guard_errors.append({
                "commitId": cid,
                "reason": f"{type(e).__name__}: {str(e)[-200:]}",
            })
            continue
        applied.append(entry)
        logger.info("[SZZ LABEL WRITE] project=%s id=%s -> defect_label=1 SZZ",
                    project_id, cid)
    invalidate_stats_cache()

    return {
        "accepted": plan["accepted"],
        "rejected": plan["rejected"],
        "applied": len(applied),
        "appliedRows": applied,
        "skipped": plan["skipped"],
        "errors": plan["errors"] + guard_errors,
    }


class _GuardReject(Exception):
    """守卫 UPDATE 未命中行（并发状态变化）。"""


# ---------------------------------------------------------------
# 标签统计
# ---------------------------------------------------------------

def invalidate_stats_cache() -> None:
    """标签写回后调用：清空进程内统计缓存（全局/项目级一并失效）。"""
    with _stats_lock:
        _stats_cache.clear()


def label_stats(conn, project_id: Optional[int] = None,
                use_cache: bool = True) -> dict:
    """返回（可按项目过滤的）defect_label 1/0/NULL 计数与来源分布。

    全表 GROUP BY 结果在进程内缓存 STATS_CACHE_TTL_SECONDS 秒；
    标签写回（apply_decisions）后会主动失效。
    """
    if use_cache:
        with _stats_lock:
            hit = _stats_cache.get(project_id)
        if hit is not None and time.monotonic() - hit[0] < STATS_CACHE_TTL_SECONDS:
            return json.loads(json.dumps(hit[1]))  # 拷贝，防止调用方污染缓存

    where = "WHERE is_deleted = 0"
    params = ()
    if project_id is not None:
        where += " AND project_id = %s"
        params = (project_id,)

    dist = {
        "total": 0, "positive": 0, "negative": 0, "unlabeled": 0,
        "bySource": {"SZZ": 0, "MANUAL": 0, "DATASET": 0, "NONE": 0},
    }
    with conn.cursor() as cur:
        cur.execute(
            "SELECT defect_label, label_source, COUNT(*) AS c FROM commit_info "
            + where + " GROUP BY defect_label, label_source",
            params,
        )
        for row in cur.fetchall():
            n = int(row["c"])
            dist["total"] += n
            label = row.get("defect_label")
            source = (row.get("label_source") or "").strip()
            if label is None:
                dist["unlabeled"] += n
            elif int(label) == 1:
                dist["positive"] += n
            else:
                dist["negative"] += n
            if source in ("SZZ", "MANUAL", "DATASET"):
                dist["bySource"][source] += n
            else:
                dist["bySource"]["NONE"] += n
    dist["labeled"] = dist["positive"] + dist["negative"]
    dist["projectId"] = project_id
    if project_id is None:
        dist["szz"] = szz_funnel()

    with _stats_lock:
        _stats_cache[project_id] = (time.monotonic(),
                                    json.loads(json.dumps(dist)))
    return dist


def szz_funnel(project_id: Optional[int] = None) -> dict:
    """汇总 Web 产物侧的标注漏斗（不查库、纯读文件）：

    - candidatesExported：最近一次候选集导出的候选数（按项目目录）；
    - acceptedDecisions / rejectedDecisions：当前审核决策文件内计数；
    - runCount：历史运行次数。
    """
    dirs = [project_dir(project_id)] if project_id is not None else [
        p for p in WEB_ROOT.glob("project_*") if p.is_dir()
    ]
    exported = 0
    accepted = 0
    rejected = 0
    run_count = 0
    for d in dirs:
        try:
            pid_text = d.name.replace("project_", "")
            pid = int(pid_text)
        except ValueError:
            continue
        exported += len(_read_csv(artifact_paths(pid)["candidates_csv"]))
        for item in load_decisions(pid).values():
            if item.get("decision") == REVIEW_ACCEPT:
                accepted += 1
            elif item.get("decision") == REVIEW_REJECT:
                rejected += 1
        run_count += len(load_run_history(pid))
    return {
        "candidatesExported": exported,
        "acceptedDecisions": accepted,
        "rejectedDecisions": rejected,
        "runCount": run_count,
    }


# ---------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------

def _to_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _to_int_or_none(value):
    text = (str(value) if value is not None else "").strip()
    if text == "":
        return None
    try:
        return int(text)
    except ValueError:
        return None
