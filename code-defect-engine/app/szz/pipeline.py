"""SZZ 主流水线：Bug-fix 识别 → 旧代码删除行 → 父版本 blame → 候选聚合。

严格只读数据库与本地 Git 仓库；本模块不写任何 defect_label。
单个 Fix Commit / 单个文件 blame 失败只记录错误并继续，不中断整批。
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from time import perf_counter
from typing import Dict, List, Optional

from app.core.logger import get_logger
from app.git.git_utils import resolve_repo_dir
from app.szz.bugfix_rules import classify_message
from app.szz.confidence import aggregate_level, evidence_level, meets_min_level
from app.szz.file_rules import classify_source_file
from app.szz.git_szz import (
    SzzGitError,
    blame_parent_file,
    get_fix_file_changes,
    merge_commit_shas,
    open_repo,
    root_commit_shas,
)
from app.szz.line_rules import LINE_BLANK, LINE_CODE, LINE_COMMENT, LINE_WS_ONLY
from app.szz.szz_cache import SzzCache, make_repo_key
from app.szz.szz_config import (
    LARGE_DELETE_LINES,
    LABEL_SOURCE_SZZ,
    SZZ_BLAME_DETECT_MOVES,
    SZZ_BLAME_IGNORE_WHITESPACE,
    SZZ_RENAME_SIMILARITY,
)

logger = get_logger(__name__)


@dataclass
class Evidence:
    fix_commit_id: int
    fix_commit_hash: str
    inducing_commit_id: Optional[int]
    inducing_commit_hash: str
    file_path: str
    line_number_parent: int
    line_content: str
    fix_file_path: str
    fix_hunk: str
    blame_author: str
    blame_time: str
    confidence: str
    reason: str
    line_type: str
    db_commit_missing: bool


@dataclass
class SzzResult:
    project: dict
    bugfix_audit: List[dict]
    evidence: List[Evidence]
    candidates: List[dict]
    report: dict


def _to_day(value) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    return datetime.strptime(text[:10], "%Y-%m-%d").date()


def _clean_text(value) -> str:
    return " ".join(str(value or "").split())


def _fetch_project_and_commits(conn, project_id: int):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, project_name, local_path FROM project WHERE id = %s",
            (project_id,),
        )
        project = cur.fetchone()
        if not project:
            raise SzzGitError(f"project 不存在：id={project_id}")
        cur.execute(
            "SELECT id, project_id, commit_hash, short_hash, commit_message, "
            "commit_time, defect_label, label_source "
            "FROM commit_info WHERE is_deleted = 0 AND project_id = %s "
            "ORDER BY commit_time ASC, id ASC",
            (project_id,),
        )
        rows = list(cur.fetchall())
    return project, rows


def run_szz_for_project(
    *,
    project: dict,
    repo_dir,
    commit_rows: List[dict],
    limit: Optional[int] = None,
    since=None,
    until=None,
    min_confidence: str = "LOW",
    force_refresh: bool = False,
    cache: Optional[SzzCache] = None,
) -> SzzResult:
    """对单个项目执行 SZZ（项目级隔离，输入仅限该项目 commit）。"""
    repo = open_repo(repo_dir)
    cache = cache or SzzCache(make_repo_key(repo_dir), force_refresh=force_refresh)
    started = perf_counter()
    since_day, until_day = _to_day(since), _to_day(until)

    root_set = root_commit_shas(repo)
    merge_set = merge_commit_shas(repo)
    rows_by_hash: Dict[str, dict] = {r["commit_hash"]: r for r in commit_rows}

    stats = Counter()
    errors: List[dict] = []
    stats["commit_total"] = len(commit_rows)

    # 1) 全量 Bug-fix 候选审计（含被排除的提交与原因）
    bugfix_audit: List[dict] = []
    fix_rows: List[dict] = []
    for row in commit_rows:
        is_merge = row["commit_hash"] in merge_set
        decision = classify_message(row.get("commit_message") or "", is_merge)
        bugfix_audit.append({
            "project_id": project["id"],
            "commit_id": row["id"],
            "commit_hash": row["commit_hash"],
            "short_hash": row.get("short_hash") or row["commit_hash"][:8],
            "commit_time": str(row["commit_time"]) if row.get("commit_time") else "",
            "commit_message": _clean_text(row.get("commit_message")),
            "matched_keywords": decision.matched_keywords,
            "excluded_reason": decision.excluded_reason,
            "is_bugfix_candidate": decision.is_candidate,
            "is_merge": decision.is_merge,
        })
        if not decision.is_candidate:
            continue
        cday = row["commit_time"].date() if hasattr(row.get("commit_time"), "date") else None
        if since_day and cday and cday < since_day:
            continue
        if until_day and cday and cday > until_day:
            continue
        fix_rows.append(row)
    stats["bugfix_candidate_count"] = len(fix_rows)
    if limit is not None:
        fix_rows = fix_rows[: max(0, int(limit))]

    evidence: List[Evidence] = []

    # 2) 逐 Fix Commit：diff 旧行 -> 批量 blame -> 过滤 -> evidence
    for fix_row in fix_rows:
        fix_hash = fix_row["commit_hash"]
        try:
            fix_commit = repo.commit(fix_hash)
            if not fix_commit.parents:
                stats["skipped_fix_root"] += 1
                continue
            parent_hash = fix_commit.parents[0].hexsha
            fix_epoch = int(fix_commit.committed_date)

            cached = cache.load_diff(fix_hash)
            if cached is not None:
                changes = cache.changes_from_dict(cached)
            else:
                changes = get_fix_file_changes(repo, parent_hash, fix_hash)
                cache.store_diff(fix_hash, parent_hash, changes)
            stats["processed_fix_commit_count"] += 1

            for change in changes:
                path_for_filter = change.old_path or change.new_path or ""
                decision = classify_source_file(
                    path_for_filter, is_binary=change.is_binary
                )
                if not decision.analyze:
                    stats[f"skipped_file_{decision.reason}"] += 1
                    continue
                if change.change_type == "DELETE":
                    # 全文件删除不整体 blame，避免海量噪声
                    stats["skipped_file_FULL_FILE_DELETE"] += 1
                    continue

                code_lines = [d for d in change.deleted if d.line_type == LINE_CODE]
                comment_lines = [d for d in change.deleted if d.line_type == LINE_COMMENT]
                stats["whitespace_only_lines"] += sum(
                    1 for d in change.deleted if d.line_type == LINE_WS_ONLY
                )
                stats["blank_lines"] += sum(
                    1 for d in change.deleted if d.line_type == LINE_BLANK
                )
                effective = code_lines + comment_lines
                if not effective:
                    continue
                stats["deleted_code_lines_analyzed"] += len(effective)
                stats["comment_evidence_lines"] += len(comment_lines)

                large_delete = len(change.deleted) > LARGE_DELETE_LINES
                blame_path = change.blame_path
                try:
                    blame_map = cache.load_blame(
                        parent_hash, blame_path,
                        ignore_whitespace=SZZ_BLAME_IGNORE_WHITESPACE,
                        detect_moves=SZZ_BLAME_DETECT_MOVES,
                    )
                    if blame_map is None:
                        blame_map = blame_parent_file(
                            repo, parent_hash, blame_path,
                            ignore_whitespace=SZZ_BLAME_IGNORE_WHITESPACE,
                            detect_moves=SZZ_BLAME_DETECT_MOVES,
                        )
                        cache.store_blame(
                            parent_hash, blame_path, blame_map,
                            ignore_whitespace=SZZ_BLAME_IGNORE_WHITESPACE,
                            detect_moves=SZZ_BLAME_DETECT_MOVES,
                        )
                except SzzGitError as e:
                    stats["blame_failed"] += len(effective)
                    errors.append({
                        "error_type": "BLAME_FAILED",
                        "error_message": str(e)[-300:],
                        "commit": fix_hash, "file": blame_path,
                    })
                    continue

                for dl in effective:
                    stats["total_blame_lines"] += 1
                    rec = blame_map.get(dl.parent_line)
                    if rec is None:
                        stats["blame_failed"] += 1
                        errors.append({
                            "error_type": "BLAME_LINE_MISSING",
                            "error_message": (
                                f"parent={parent_hash[:8]} line={dl.parent_line} "
                                f"not found in blame output"
                            ),
                            "commit": fix_hash, "file": blame_path,
                        })
                        continue
                    stats["blame_success"] += 1

                    if rec.sha == fix_hash:
                        stats["dropped_self"] += 1
                        continue
                    if rec.committer_time and rec.committer_time >= fix_epoch:
                        stats["dropped_future_time"] += 1
                        continue

                    inducing_row = rows_by_hash.get(rec.sha)
                    is_root = bool(rec.boundary) or rec.sha in root_set
                    is_merge = rec.sha in merge_set
                    level = evidence_level(
                        line_type=dl.line_type, is_root=is_root,
                        is_merge=is_merge, large_delete=large_delete,
                    )
                    reasons = []
                    if dl.line_type == LINE_COMMENT:
                        reasons.append("COMMENT_ONLY")
                    if is_root:
                        reasons.append("ROOT_COMMIT")
                    if is_merge:
                        reasons.append("MERGE_COMMIT")
                    if large_delete:
                        reasons.append("LARGE_DELETE")
                    if not reasons:
                        reasons.append("DELETED_CODE_LINE")

                    evidence.append(Evidence(
                        fix_commit_id=fix_row["id"],
                        fix_commit_hash=fix_hash,
                        inducing_commit_id=(
                            inducing_row["id"] if inducing_row else None
                        ),
                        inducing_commit_hash=rec.sha,
                        file_path=blame_path,
                        line_number_parent=dl.parent_line,
                        line_content=dl.content.strip()[:1000],
                        fix_file_path=change.new_path or change.old_path,
                        fix_hunk=dl.hunk_header,
                        blame_author=rec.author,
                        blame_time=datetime.fromtimestamp(
                            rec.committer_time
                        ).strftime("%Y-%m-%d %H:%M:%S") if rec.committer_time else "",
                        confidence=level,
                        reason=";".join(reasons),
                        line_type=dl.line_type,
                        db_commit_missing=inducing_row is None,
                    ))
        except SzzGitError as e:
            stats["failed_fix_commits"] += 1
            errors.append({
                "error_type": "FIX_COMMIT_FAILED",
                "error_message": str(e)[-300:],
                "commit": fix_hash, "file": None,
            })
            continue
        except Exception as e:  # noqa: BLE001 - 单 commit 任何异常都不得中断整批
            stats["failed_fix_commits"] += 1
            errors.append({
                "error_type": type(e).__name__,
                "error_message": str(e)[-300:],
                "commit": fix_hash, "file": None,
            })
            logger.exception("unexpected SZZ failure fix=%s", fix_hash)
            continue

    # 3) 聚合 inducing commit（DB 缺失的仅保留在 evidence，不进入候选表）
    grouped: Dict[str, dict] = defaultdict(lambda: {
        "levels": [], "fix_hashes": set(), "files": set(), "evidence_count": 0,
    })
    db_missing_evidence = 0
    for ev in evidence:
        if ev.db_commit_missing:
            db_missing_evidence += 1
            continue
        g = grouped[ev.inducing_commit_hash]
        g["levels"].append(ev.confidence)
        g["fix_hashes"].add(ev.fix_commit_hash)
        g["files"].add(ev.file_path)
        g["evidence_count"] += 1

    candidates: List[dict] = []
    for inducing_hash, g in grouped.items():
        row = rows_by_hash[inducing_hash]
        fix_hashes = sorted(g["fix_hashes"])
        level = aggregate_level(
            g["levels"], g["evidence_count"], len(g["files"]), len(fix_hashes)
        )
        candidates.append({
            "project_id": project["id"],
            "inducing_commit_id": row["id"],
            "inducing_commit_hash": inducing_hash,
            "inducing_commit_time": (
                str(row["commit_time"]) if row.get("commit_time") else ""
            ),
            "inducing_commit_message": _clean_text(row.get("commit_message")),
            "fix_commit_count": len(fix_hashes),
            "fix_commit_hashes": fix_hashes,
            "evidence_count": g["evidence_count"],
            "affected_files": len(g["files"]),
            "line_count": g["evidence_count"],
            "confidence": level,
            "current_defect_label": (
                "" if row.get("defect_label") is None else int(row["defect_label"])
            ),
            "current_label_source": row.get("label_source") or "",
            "suggested_label": 1,
        })
    candidates.sort(
        key=lambda c: (
            -{"HIGH": 3, "MEDIUM": 2, "LOW": 1}[c["confidence"]],
            -c["evidence_count"], c["inducing_commit_id"],
        )
    )

    exported = [c for c in candidates if meets_min_level(c["confidence"], min_confidence)]

    conflict_ids = {
        c["inducing_commit_id"] for c in candidates
        if c["current_defect_label"] == 0
    }
    unlabeled = sum(1 for c in candidates if c["current_defect_label"] == "")
    positive_consistent = sum(1 for c in candidates if c["current_defect_label"] == 1)
    conf_dist = Counter(c["confidence"] for c in candidates)

    report = {
        "project": {
            "project_id": project["id"],
            "project_name": project.get("project_name"),
            "local_path": project.get("local_path"),
        },
        "filters": {
            "limit": limit, "since": str(since_day) if since_day else None,
            "until": str(until_day) if until_day else None,
            "min_confidence": min_confidence, "force_refresh": force_refresh,
        },
        "bszz": {
            "ignore_whitespace": SZZ_BLAME_IGNORE_WHITESPACE,
            "detect_moves": SZZ_BLAME_DETECT_MOVES,
            "rename_similarity": SZZ_RENAME_SIMILARITY,
        },
        "commit_total": stats["commit_total"],
        "bugfix_candidate_count": stats["bugfix_candidate_count"],
        "processed_fix_commit_count": stats["processed_fix_commit_count"],
        "failed_fix_commits": stats["failed_fix_commits"],
        "skipped_fix_root": stats["skipped_fix_root"],
        "deleted_code_lines_analyzed": stats["deleted_code_lines_analyzed"],
        "whitespace_only_lines": stats["whitespace_only_lines"],
        "blank_lines": stats["blank_lines"],
        "comment_evidence_lines": stats["comment_evidence_lines"],
        "total_blame_lines": stats["total_blame_lines"],
        "blame_success_count": stats["blame_success"],
        "blame_failure_count": stats["blame_failed"],
        "dropped_self_commit": stats["dropped_self"],
        "dropped_future_time": stats["dropped_future_time"],
        "db_missing_evidence": db_missing_evidence,
        "unique_inducing_candidates": len(candidates),
        "exported_candidates": len(exported),
        "confidence_distribution": {
            "HIGH": conf_dist.get("HIGH", 0),
            "MEDIUM": conf_dist.get("MEDIUM", 0),
            "LOW": conf_dist.get("LOW", 0),
        },
        "existing_label_conflicts": len(conflict_ids),
        "existing_positive_consistent": positive_consistent,
        "unlabeled_inducing_candidates": unlabeled,
        "skipped_files": {
            k.replace("skipped_file_", ""): v
            for k, v in sorted(stats.items()) if k.startswith("skipped_file_")
        },
        "cache": cache.stats.as_dict(),
        "errors": errors[:100],
        "error_count": len(errors),
        "runtime_seconds": round(perf_counter() - started, 3),
        "label_policy": (
            "candidate-only; no defect_label written; ACCEPT + explicit --apply required"
        ),
    }

    repo.close()
    return SzzResult(
        project=project, bugfix_audit=bugfix_audit,
        evidence=evidence, candidates=exported, report=report,
    )


def run_szz(project_id: int, **kwargs) -> SzzResult:
    """DB 连接 + 仓库解析后执行项目级 SZZ（CLI 入口）。"""
    from app.finetune.data_source import connect_db

    conn = connect_db()
    try:
        project, rows = _fetch_project_and_commits(conn, project_id)
    finally:
        conn.close()

    if not project.get("local_path"):
        raise SzzGitError(
            f"project id={project_id} 没有 local_path，无法执行本地 Git SZZ"
        )
    repo_dir = resolve_repo_dir(project["local_path"])
    return run_szz_for_project(
        project=project, repo_dir=repo_dir, commit_rows=rows, **kwargs
    )
