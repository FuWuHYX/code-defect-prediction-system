"""标签审计与标签扩充准备工具（严格只读）。

- audit_labels：统计 commit 总数 / defect_label 0/1/NULL / label_source 分布，
  输出 results/label_audit.json 与 .csv；
- export_labeling_candidates：导出 defect_label IS NULL 的候选样本到
  outputs/labeling_candidates.csv，供后续人工标注或 SZZ 使用；
- 本模块绝不 UPDATE/INSERT defect_label，绝不生成伪标签；
- assert_no_protected_labels：MANUAL / DATASET 为受保护真实标签，
  任何未来写入（含 SZZ）前必须先通过该检查。
"""

import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from app.core.logger import get_logger
from app.finetune.finetune_config import (
    LABEL_AUDIT_CSV,
    LABEL_AUDIT_JSON,
    LABELING_CANDIDATES_CSV,
)

logger = get_logger(__name__)

PROTECTED_SOURCES = frozenset({"MANUAL", "DATASET"})

CANDIDATE_FIELDS = [
    "commit_id", "commit_hash", "commit_time", "author_name", "commit_message",
    "added_lines", "deleted_lines", "changed_files",
    "current_defect_label", "label_source", "file_paths", "diff_summary",
]


class LabelProtectionError(RuntimeError):
    """试图改动受保护的 MANUAL / DATASET 真实标签。"""


def assert_no_protected_labels(rows: Iterable[dict], action: str = "write") -> None:
    """标签写入前保护检查：任何行 label_source ∈ {MANUAL, DATASET} 即拒绝。

    rows 中每行至少包含 label_source 字段；defect_label 行也可传入。
    """
    violated = []
    for row in rows:
        src = (row.get("label_source") or "").strip()
        if src in PROTECTED_SOURCES:
            violated.append(
                f"commit_id={row.get('commit_id')} label_source={src}"
            )
    if violated:
        raise LabelProtectionError(
            f"拒绝执行 {action}：以下样本带受保护真实标签，禁止覆盖："
            f"{violated[:10]}" + (f"（共 {len(violated)} 条）" if len(violated) > 10 else "")
        )


def audit_labels(conn, *, persist: bool = True,
                 json_path: Path = LABEL_AUDIT_JSON,
                 csv_path: Path = LABEL_AUDIT_CSV) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
              COUNT(*) AS total,
              SUM(is_deleted = 1) AS deleted,
              SUM(defect_label = 0) AS label_0,
              SUM(defect_label = 1) AS label_1,
              SUM(defect_label IS NULL) AS label_null
            FROM commit_info
            """
        )
        overall = cur.fetchone()
        cur.execute(
            """
            SELECT COALESCE(label_source, 'NULL') AS label_source,
                   COALESCE(defect_label, 'NULL') AS defect_label,
                   COUNT(*) AS cnt
            FROM commit_info
            WHERE is_deleted = 0
            GROUP BY label_source, defect_label
            ORDER BY label_source, defect_label
            """
        )
        cross_rows = list(cur.fetchall())

    by_source: Dict[str, Dict[str, int]] = {}
    for r in cross_rows:
        src, lab, cnt = r["label_source"], str(r["defect_label"]), int(r["cnt"])
        bucket = by_source.setdefault(
            src, {"total": 0, "label_0": 0, "label_1": 0, "label_null": 0}
        )
        key = {"0": "label_0", "1": "label_1", "NULL": "label_null"}.get(lab, "label_null")
        bucket[key] += cnt
        bucket["total"] += cnt

    active_total = int(overall["total"] - (overall["deleted"] or 0))
    report = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scope": "commit_info (read-only)",
        "overall": {
            "total_rows": int(overall["total"]),
            "is_deleted_0": active_total,
            "is_deleted_1": int(overall["deleted"] or 0),
            "defect_label_0": int(overall["label_0"] or 0),
            "defect_label_1": int(overall["label_1"] or 0),
            "defect_label_null": int(overall["label_null"] or 0),
        },
        "active_breakdown": {
            "normal_label_0": int(overall["label_0"] or 0),
            "defect_label_1": int(overall["label_1"] or 0),
            "unlabeled_null": int(overall["label_null"] or 0),
        },
        "by_label_source": by_source,
        "protected_sources": sorted(PROTECTED_SOURCES),
        "cross_table": [
            {"label_source": r["label_source"], "defect_label": str(r["defect_label"]),
             "count": int(r["cnt"])}
            for r in cross_rows
        ],
    }

    if persist:
        json_path = Path(json_path)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        with open(Path(csv_path), "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["label_source", "defect_label", "count"])
            for r in cross_rows:
                writer.writerow([r["label_source"], str(r["defect_label"]), int(r["cnt"])])
        logger.info("label audit written: %s / %s", json_path, csv_path)
    return report


def _fetch_candidate_rows(conn) -> List[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, commit_hash, commit_time, author_name, commit_message,
                   added_lines, deleted_lines, changed_files,
                   defect_label, label_source
            FROM commit_info
            WHERE is_deleted = 0 AND defect_label IS NULL
            ORDER BY commit_time DESC, id DESC
            """
        )
        return list(cur.fetchall())


def _fetch_file_summaries(conn, commit_ids: Sequence[int]) -> Dict[int, dict]:
    if not commit_ids:
        return {}
    result: Dict[int, dict] = {}
    # 防止超大 IN 列表，分批查询
    batch = 500
    with conn.cursor() as cur:
        for start in range(0, len(commit_ids), batch):
            ids = commit_ids[start:start + batch]
            placeholders = ",".join(["%s"] * len(ids))
            cur.execute(
                f"""
                SELECT commit_id, new_file_path, old_file_path, file_extension,
                       change_type, added_lines, deleted_lines
                FROM commit_file
                WHERE commit_id IN ({placeholders})
                ORDER BY id
                """,
                ids,
            )
            for r in cur.fetchall():
                cid = int(r["commit_id"])
                agg = result.setdefault(
                    cid, {"paths": [], "exts": Counter(),
                          "changes": Counter(), "added": 0, "deleted": 0}
                )
                path = r.get("new_file_path") or r.get("old_file_path")
                if path:
                    agg["paths"].append(path)
                if r.get("file_extension"):
                    agg["exts"][r["file_extension"]] += 1
                if r.get("change_type"):
                    agg["changes"][r["change_type"]] += 1
                agg["added"] += int(r.get("added_lines") or 0)
                agg["deleted"] += int(r.get("deleted_lines") or 0)
    return result


def export_labeling_candidates(
    conn, *, limit: Optional[int] = None,
    output_path: Path = LABELING_CANDIDATES_CSV,
    persist: bool = True,
) -> dict:
    rows = _fetch_candidate_rows(conn)
    if limit is not None:
        rows = rows[:limit]
    summaries = _fetch_file_summaries(conn, [int(r["id"]) for r in rows])

    records = []
    for r in rows:
        agg = summaries.get(int(r["id"]))
        if agg:
            uniq_paths = list(dict.fromkeys(agg["paths"]))
            file_paths = "; ".join(uniq_paths[:50])
            if len(uniq_paths) > 50:
                file_paths += f"; ...(+{len(uniq_paths) - 50} more)"
            top_ext = ",".join(f"{k}:{v}" for k, v in agg["exts"].most_common(5))
            changes = ",".join(f"{k}:{v}" for k, v in sorted(agg["changes"].items()))
            diff_summary = (
                f"{len(uniq_paths)} tracked files; "
                f"db_added={agg['added']},db_deleted={agg['deleted']}; "
                f"changes=[{changes}]; ext=[{top_ext}]"
            )
        else:
            file_paths = ""
            diff_summary = "no commit_file rows (diff may be rebuilt from local git)"

        records.append({
            "commit_id": int(r["id"]),
            "commit_hash": r["commit_hash"],
            "commit_time": str(r["commit_time"]) if r.get("commit_time") else "",
            "author_name": r.get("author_name") or "",
            "commit_message": (r.get("commit_message") or "").replace("\r", " ").replace("\n", " "),
            "added_lines": int(r.get("added_lines") or 0),
            "deleted_lines": int(r.get("deleted_lines") or 0),
            "changed_files": int(r.get("changed_files") or 0),
            "current_defect_label": "",
            "label_source": "",
            "file_paths": file_paths,
            "diff_summary": diff_summary,
        })

    if persist:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=CANDIDATE_FIELDS)
            writer.writeheader()
            writer.writerows(records)
        logger.info("labeling candidates exported: %s (rows=%d)", output_path, len(records))

    return {"rows": len(records), "path": str(output_path), "records": records}
