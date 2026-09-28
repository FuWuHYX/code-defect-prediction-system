"""SZZ 产物导出：Bug-fix 审计 / inducing 候选 / evidence / 人工审核 / 报告。

全部为新增文件（utf-8-sig 便于 Excel 打开中文不乱码），
不修改数据库、不触碰任何正式标签。
"""

import csv
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from app.core.logger import get_logger
from app.szz.pipeline import Evidence, SzzResult
from app.szz.szz_config import (
    BUGFIX_CANDIDATES_CSV,
    BUGFIX_CANDIDATES_JSON,
    EVIDENCE_CSV,
    INDUCING_CANDIDATES_CSV,
    REVIEW_CSV,
    SZZ_REPORT_JSON,
)

logger = get_logger(__name__)

BUGFIX_AUDIT_FIELDS = [
    "project_id", "commit_id", "commit_hash", "short_hash", "commit_time",
    "commit_message", "matched_keywords", "excluded_reason",
    "is_bugfix_candidate", "is_merge",
]

CANDIDATE_FIELDS = [
    "project_id",
    "inducing_commit_id", "inducing_commit_hash", "inducing_commit_time",
    "inducing_commit_message",
    "fix_commit_count", "evidence_count", "affected_files",
    "confidence",
    "current_defect_label", "current_label_source",
    "suggested_label",
    "fix_commit_hashes",
]

EVIDENCE_FIELDS = [
    "fix_commit_id", "fix_commit_hash",
    "inducing_commit_id", "inducing_commit_hash",
    "file_path", "line_number_parent", "line_content",
    "fix_file_path", "fix_hunk",
    "blame_author", "blame_time",
    "line_type", "confidence", "reason", "db_commit_missing",
]

REVIEW_FIELDS = [
    "inducing_commit_id", "commit_hash", "commit_time", "commit_message",
    "fix_commit_hashes", "evidence_count", "affected_files", "confidence",
    "current_defect_label", "current_label_source", "suggested_label",
    "review_result", "review_note",
]


def _write_csv(path: Path, fieldnames, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def export_all(result: SzzResult, *,
               bugfix_csv=BUGFIX_CANDIDATES_CSV,
               bugfix_json=BUGFIX_CANDIDATES_JSON,
               candidates_csv=INDUCING_CANDIDATES_CSV,
               evidence_csv=EVIDENCE_CSV,
               review_csv=REVIEW_CSV,
               report_json=SZZ_REPORT_JSON) -> dict:
    """写出全部 SZZ 产物，返回路径清单。"""
    bugfix_rows = [
        {
            **r,
            "matched_keywords": "|".join(r["matched_keywords"]),
            "is_bugfix_candidate": int(r["is_bugfix_candidate"]),
            "is_merge": int(r["is_merge"]),
        }
        for r in result.bugfix_audit
    ]
    _write_csv(bugfix_csv, BUGFIX_AUDIT_FIELDS, bugfix_rows)
    _write_json(bugfix_json, {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "project": result.report["project"],
        "total": len(result.bugfix_audit),
        "candidate_count": sum(1 for r in result.bugfix_audit if r["is_bugfix_candidate"]),
        "commits": result.bugfix_audit,
    })

    candidate_rows = [
        {
            **c,
            "fix_commit_hashes": ";".join(c["fix_commit_hashes"]),
        }
        for c in result.candidates
    ]
    _write_csv(candidates_csv, CANDIDATE_FIELDS, candidate_rows)

    # evidence 保留 db_missing 行（带 db_commit_missing 标记），完整可追溯
    evidence_rows = [asdict(ev) for ev in result.evidence]
    _write_csv(evidence_csv, EVIDENCE_FIELDS, evidence_rows)

    review_rows = [
        {
            "inducing_commit_id": c["inducing_commit_id"],
            "commit_hash": c["inducing_commit_hash"],
            "commit_time": c["inducing_commit_time"],
            "commit_message": c["inducing_commit_message"],
            "fix_commit_hashes": ";".join(c["fix_commit_hashes"]),
            "evidence_count": c["evidence_count"],
            "affected_files": c["affected_files"],
            "confidence": c["confidence"],
            "current_defect_label": c["current_defect_label"],
            "current_label_source": c["current_label_source"],
            "suggested_label": c["suggested_label"],
            "review_result": "",
            "review_note": "",
        }
        for c in result.candidates
    ]
    _write_csv(review_csv, REVIEW_FIELDS, review_rows)

    report = dict(result.report)
    report["generated_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report["artifacts"] = {
        "bugfix_candidates_csv": str(bugfix_csv),
        "bugfix_candidates_json": str(bugfix_json),
        "inducing_candidates_csv": str(candidates_csv),
        "evidence_csv": str(evidence_csv),
        "review_csv": str(review_csv),
    }
    _write_json(report_json, report)

    paths = {
        "bugfix_csv": str(bugfix_csv), "bugfix_json": str(bugfix_json),
        "candidates_csv": str(candidates_csv), "evidence_csv": str(evidence_csv),
        "review_csv": str(review_csv), "report_json": str(report_json),
    }
    logger.info("SZZ artifacts exported: %s", paths)
    return paths
