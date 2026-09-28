"""多项目批量采集：clone/pull → Commit → Diff → 15 维 JIT 特征 → MySQL。

断点续采：以数据库为唯一进度事实源——
    commit 已存在（project_id + commit_hash 唯一键命中）→ 跳过；
    commit_file 已有该 commit 行 → 跳过 diff 写入；
    feature_data 已有 (commit_id, feature_version) → 跳过特征。
额外把每项目进度写到 data/collection/<project_key>_progress.json 便于人工查看。

隔离与容错：
    - commit 唯一键为 (project_id, commit_hash)，hash 绝不作为全局唯一键；
    - 单项目失败只记入报告并继续下一个项目；
    - 单 commit 的 diff / 特征失败只跳过该 commit 对应部分，不影响整体。

标签安全：本模块绝不写 defect_label / label_source（采集的 commit 全部
defect_label=NULL，等待 SZZ + 人工审核流程）。
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.core.config import BASE_DIR
from app.core.logger import get_logger
from app.data_collection.config_loader import ProjectSpec
from app.finetune.finetune_config import DB_CONFIG

logger = get_logger(__name__)

# 单文件 diff 存储上限（超过则截断存储并打标记，防止极端巨型 diff 撑爆 LONGTEXT）
DIFF_MAX_CHARS = int(__import__("os").getenv("COLLECT_DIFF_MAX_CHARS", "1000000"))
DIFF_TRUNCATE_MARK = "\n@@ [COLLECT] diff_text truncated by collector @@\n"

# 进度文件目录
COLLECTION_DATA_DIR = Path(__import__("os").getenv(
    "COLLECTION_DATA_DIR", str(BASE_DIR / "data" / "collection")
))
# 采集报告固定输出
COLLECTION_REPORT_JSON = Path(__import__("os").getenv(
    "COLLECTION_REPORT_JSON", str(BASE_DIR / "results" / "project_collection_report.json")
))


class CollectionError(RuntimeError):
    """采集业务错误（项目级失败时收集到报告中）。"""


@dataclass
class ProjectStats:
    """单项目采集统计。"""

    name: str
    status: str = "PENDING"              # SUCCESS / FAILED / SKIPPED
    project_id: Optional[int] = None
    operation: str = ""                  # CLONE / PULL
    head_hash: str = ""
    commits_total: int = 0
    commits_inserted: int = 0
    commits_skipped: int = 0
    files_inserted: int = 0
    features_extracted: int = 0
    features_skipped: int = 0
    diff_failed: int = 0
    feature_failed: int = 0
    elapsed_seconds: float = 0.0
    error: str = ""
    failures: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "project_id": self.project_id,
            "operation": self.operation,
            "head_hash": self.head_hash,
            "commits_total": self.commits_total,
            "commits_inserted": self.commits_inserted,
            "commits_skipped": self.commits_skipped,
            "files_inserted": self.files_inserted,
            "features_extracted": self.features_extracted,
            "features_skipped": self.features_skipped,
            "diff_failed": self.diff_failed,
            "feature_failed": self.feature_failed,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "error": self.error,
            "failures": self.failures[:50],
            "failure_count": len(self.failures),
        }


def connect_db_write():
    """采集专用连接（与只读 finetune 连接同一套配置；写操作仅限本模块表）。"""
    import pymysql
    from pymysql.cursors import DictCursor

    cfg = dict(DB_CONFIG)
    cfg.pop("cursorclass", None)
    return pymysql.connect(cursorclass=DictCursor, **cfg)


def _dt_text(value: str) -> str:
    """commit_time 'YYYY-MM-DDTHH:MM:SS' -> 'YYYY-MM-DD HH:MM:SS'（MySQL DATETIME）。"""
    return str(value).replace("T", " ")[:19]


def ensure_project_row(conn, spec: ProjectSpec) -> int:
    """按 project_key 查找项目行；不存在则创建（不覆盖既有项目）。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM project WHERE project_key = %s AND is_deleted = 0",
            (spec.name,),
        )
        row = cur.fetchone()
        if row:
            return int(row["id"])
        provider = "GITHUB" if "github.com" in spec.url.lower() else "GIT"
        cur.execute(
            """
            INSERT INTO project
              (project_name, project_key, description, language, repository_url,
               repository_provider, default_branch, local_path, sync_status, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'SUCCESS', 'CREATED')
            """,
            (
                spec.name, spec.name, spec.description or spec.name,
                spec.language, spec.url, provider, spec.branch,
                f"./repositories/{spec.name}",
            ),
        )
        conn.commit()
        logger.info("project row created: %s id=%s", spec.name, cur.lastrowid)
        return int(cur.lastrowid)


def _commit_exists(cur, project_id: int, commit_hash: str) -> bool:
    cur.execute(
        "SELECT 1 FROM commit_info WHERE project_id = %s AND commit_hash = %s",
        (project_id, commit_hash),
    )
    return cur.fetchone() is not None


def _files_exist(cur, commit_id: int) -> bool:
    cur.execute("SELECT 1 FROM commit_file WHERE commit_id = %s LIMIT 1", (commit_id,))
    return cur.fetchone() is not None


def _feature_exists(cur, commit_id: int, feature_version: str) -> bool:
    cur.execute(
        "SELECT 1 FROM feature_data WHERE commit_id = %s AND feature_version = %s",
        (commit_id, feature_version),
    )
    return cur.fetchone() is not None


def _insert_commit_row(cur, project_id: int, c) -> int:
    cur.execute(
        """
        INSERT INTO commit_info
          (project_id, commit_hash, short_hash, parent_hash, author_name,
           author_email, committer_name, commit_message, commit_time)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            project_id, c.commit_hash, c.short_hash, c.parent_hash,
            c.author_name, c.author_email, c.committer_name,
            c.commit_message, _dt_text(c.commit_time),
        ),
    )
    return int(cur.lastrowid)


def _insert_commit_files(cur, commit_id: int, files) -> tuple:
    """写入 commit_file 批量行；返回 (files_inserted, total_added, total_deleted)。"""
    rows = []
    added_total = deleted_total = 0
    for f in files:
        diff_text = f.diff_text
        if diff_text is not None and len(diff_text) > DIFF_MAX_CHARS:
            diff_text = diff_text[:DIFF_MAX_CHARS] + DIFF_TRUNCATE_MARK
        path = f.new_file_path or f.old_file_path or f.file_name or "unknown"
        rows.append((
            commit_id, f.old_file_path, f.new_file_path,
            (path or "unknown")[:255], getattr(f, "file_extension", None),
            f.change_type or "MODIFY", int(f.added_lines or 0),
            int(f.deleted_lines or 0), diff_text,
        ))
        added_total += int(f.added_lines or 0)
        deleted_total += int(f.deleted_lines or 0)
    if rows:
        cur.executemany(
            """
            INSERT INTO commit_file
              (commit_id, old_file_path, new_file_path, file_name,
               file_extension, change_type, added_lines, deleted_lines, diff_text)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            rows,
        )
    return len(rows), added_total, deleted_total


def _update_commit_stats(cur, commit_id: int, added: int, deleted: int, nf: int):
    cur.execute(
        """
        UPDATE commit_info
        SET added_lines = %s, deleted_lines = %s, changed_files = %s
        WHERE id = %s
        """,
        (added, deleted, nf, commit_id),
    )


def _insert_feature_row(cur, commit_id: int, result) -> None:
    """按 feature_data 列写入 15 维特征（INSERT IGNORE：重跑幂等）。"""
    code = result.code_features
    beh = result.change_behavior_features
    cur.execute(
        """
        INSERT IGNORE INTO feature_data
          (commit_id, la, ld, lt, nf, nd, ns, entropy, nuc, age, ndev,
           exp, rexp, sexp, complexity, method_count, feature_version)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            commit_id,
            float(code.la), float(code.ld), float(code.lt),
            int(beh.nf), int(beh.nd), int(beh.ns), float(beh.entropy),
            int(beh.nuc), float(beh.age), int(beh.ndev),
            float(beh.exp), float(beh.rexp), float(beh.sexp),
            float(code.complexity), int(code.method_count),
            result.feature_version or "v1",
        ),
    )


def _write_progress(name: str, stats: ProjectStats) -> None:
    COLLECTION_DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        **stats.as_dict(),
    }
    with open(COLLECTION_DATA_DIR / f"{name}_progress.json", "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


def collect_project(spec: ProjectSpec, conn, skip_features: bool = False) -> ProjectStats:
    """采集单个项目（clone/pull + commit + diff + 特征），失败抛 CollectionError。"""
    from time import perf_counter

    from app.feature.feature_extractor import extract_features
    from app.feature.feature_utils import DEFAULT_FEATURE_VERSION
    from app.git.commit_parser import parse_commits
    from app.git.diff_parser import parse_commit_diff
    from app.git.repository_service import sync_repository

    stats = ProjectStats(name=spec.name)
    started = perf_counter()

    project_id = ensure_project_row(conn, spec)
    stats.project_id = project_id

    # 1) clone / pull（复用 URL 白名单 / 分支校验 / Windows 硬超时）
    sync = sync_repository(
        project_id, spec.url, spec.branch, f"./repositories/{spec.name}"
    )
    stats.operation = sync.operation
    stats.head_hash = sync.head_hash
    local_path = sync.local_path

    # 2) commit 解析（新→旧；max_commits 已在上限内）
    parsed = parse_commits(project_id, local_path, spec.branch, spec.max_commits)
    stats.commits_total = parsed.total
    logger.info("[%s] commits parsed: %d", spec.name, parsed.total)

    with conn.cursor() as cur:
        for i, c in enumerate(parsed.commits, 1):
            # 断点续采核心：DB 已存在即跳过（幂等）
            if _commit_exists(cur, project_id, c.commit_hash):
                stats.commits_skipped += 1
                if i % 50 == 0:
                    logger.info("[%s] progress %d/%d (skipped=%d)",
                                spec.name, i, parsed.total, stats.commits_skipped)
                continue

            commit_id = _insert_commit_row(cur, project_id, c)

            # 3) diff → commit_file
            try:
                diff_result = parse_commit_diff(local_path, c.commit_hash)
                n_files, added, deleted = _insert_commit_files(
                    cur, commit_id, diff_result.files
                )
                _update_commit_stats(cur, commit_id, added, deleted, n_files)
                stats.files_inserted += n_files
                conn.commit()
            except Exception as e:  # noqa: BLE001 - 单 commit 失败不中断整批
                conn.rollback()
                stats.diff_failed += 1
                stats.failures.append(f"diff {c.commit_hash}: {e}")
                logger.warning("[%s] diff failed %s: %s", spec.name, c.commit_hash, e)

            # 4) 15 维 JIT 特征
            if skip_features:
                continue
            try:
                if _feature_exists(cur, commit_id, DEFAULT_FEATURE_VERSION):
                    stats.features_skipped += 1
                    continue
                feature = extract_features(local_path, c.commit_hash)
                _insert_feature_row(cur, commit_id, feature)
                conn.commit()
                stats.features_extracted += 1
            except Exception as e:  # noqa: BLE001
                conn.rollback()
                stats.feature_failed += 1
                stats.failures.append(f"feature {c.commit_hash}: {e}")
                logger.warning("[%s] feature failed %s: %s",
                               spec.name, c.commit_hash, e)

            if i % 25 == 0:
                _write_progress(spec.name, stats)
                logger.info(
                    "[%s] progress %d/%d inserted=%d skipped=%d",
                    spec.name, i, parsed.total,
                    stats.commits_inserted, stats.commits_skipped,
                )

    stats.commits_inserted = stats.commits_total - stats.commits_skipped \
        - stats.diff_failed
    stats.status = "SUCCESS"
    stats.elapsed_seconds = perf_counter() - started
    _write_progress(spec.name, stats)
    return stats


def run_collection(
    specs: List[ProjectSpec],
    *,
    skip_features: bool = False,
    conn=None,
    report_path=None,
) -> dict:
    """批量采集：单项目失败不终止全部；输出 results/project_collection_report.json。"""
    own_conn = conn is None
    if own_conn:
        conn = connect_db_write()

    started = datetime.now()
    all_stats: List[ProjectStats] = []
    try:
        for spec in specs:
            logger.info("=" * 60)
            logger.info("collecting project: %s (%s)", spec.name, spec.url)
            try:
                stats = collect_project(spec, conn, skip_features=skip_features)
            except Exception as e:  # noqa: BLE001 - 单项目失败隔离
                logger.exception("[%s] collection failed", spec.name)
                stats = ProjectStats(
                    name=spec.name, status="FAILED", error=f"{e}"
                )
                try:
                    # 项目行可能已创建，补齐 id 便于排查
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT id FROM project WHERE project_key = %s",
                            (spec.name,),
                        )
                        row = cur.fetchone()
                        if row:
                            stats.project_id = int(row["id"])
                except Exception:  # noqa: BLE001
                    pass
            all_stats.append(stats)
            logger.info("[%s] done: %s", spec.name, stats.status)
    finally:
        if own_conn:
            conn.close()

    totals = {
        "projects": len(all_stats),
        "success": sum(1 for s in all_stats if s.status == "SUCCESS"),
        "failed": sum(1 for s in all_stats if s.status == "FAILED"),
        "commits_inserted": sum(s.commits_inserted for s in all_stats),
        "files_inserted": sum(s.files_inserted for s in all_stats),
        "features_extracted": sum(s.features_extracted for s in all_stats),
    }
    report = {
        "generated_time": started.strftime("%Y-%m-%d %H:%M:%S"),
        "finished_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "totals": totals,
        "label_policy": (
            "collection only; all defect_label stay NULL; "
            "labels come from SZZ + human review only"
        ),
        "projects": [s.as_dict() for s in all_stats],
    }
    report_path = Path(report_path or COLLECTION_REPORT_JSON)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    logger.info("collection report written: %s (totals=%s)", report_path, totals)
    return report
