"""Safe Negative 候选构建（只出候选，绝不写 defect_label=0）。

规则（全部满足才进入候选）：
    R1  defect_label IS NULL（已有标签的 commit 绝不重复处理）
    R2  非 bug-fix 提交（message 关键词不命中）
    R3  非 revert
    R4  非 merge
    R5  非 SZZ 追溯对象（不在 inducing 候选集合中）
    R6  非文档-only（至少包含一个源码文件变更）
    R7  修改规模合理：0 < added+deleted <= max_changed_lines
    R8  在 SZZ 证据窗口内未被任何后续 fix blame（即不在 inducing 集合）

置信分级：
    HIGH_CONFIDENCE_NEGATIVE：项目已有 SZZ 产物覆盖 + 全部规则满足 + 文件数 <= 20
    NEGATIVE_CANDIDATE      ：SZZ 产物缺失（覆盖性不足）但其余规则满足

输出 negative_candidates.csv，仍需人工审核确认后才可作为负样本
（由 label_tools / 数据集构建流程按 label_source=MANUAL 导入，本模块不写库）。
"""

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

from app.core.logger import get_logger
from app.szz.bugfix_rules import classify_message

logger = get_logger(__name__)

DEFAULT_MAX_CHANGED_LINES = 200
DEFAULT_MAX_FILES = 20

NEGATIVE_FIELDS = [
    "project", "project_id", "commit_id", "commit_hash", "commit_time",
    "commit_message", "la", "ld", "changed_files",
    "changed_lines", "szz_artifacts_present", "negative_flag",
    "review_result", "review_note",
]

FLAG_HIGH = "HIGH_CONFIDENCE_NEGATIVE"
FLAG_NORMAL = "NEGATIVE_CANDIDATE"


@dataclass
class NegativeCandidateInput:
    """单项目负样本候选筛选的输入（全部为纯数据，便于单测）。"""

    project_key: str
    project_id: int
    commit_rows: List[dict]           # commit_info 行（id/hash/message/time/label/...）
    source_file_hashes: Set[str]      # 含源码文件变更的 commit hash 集合
    merge_hashes: Set[str]            # merge commit hash 集合
    inducing_hashes: Set[str]         # SZZ inducing 候选 hash 集合
    bugfix_candidate_hashes: Set[str] # SZZ bugfix 候选 hash 集合
    szz_artifacts_present: bool       # 该项目是否存在 SZZ 产物
    added_by_hash: Dict[str, int] = field(default_factory=dict)
    deleted_by_hash: Dict[str, int] = field(default_factory=dict)
    files_by_hash: Dict[str, int] = field(default_factory=dict)


def is_revert_message(message: str) -> bool:
    text = (message or "").strip().lower()
    return text.startswith("revert ") or "this reverts commit" in text


def select_negative_candidates(
    inp: NegativeCandidateInput,
    *,
    max_changed_lines: int = DEFAULT_MAX_CHANGED_LINES,
    max_files: int = DEFAULT_MAX_FILES,
) -> List[dict]:
    """纯规则筛选（不访问 DB / Git），返回候选行列表。"""
    candidates: List[dict] = []
    for row in inp.commit_rows:
        label = row.get("defect_label")
        if label is not None and int(label) in (0, 1):
            continue  # R1：已有标签不处理
        commit_hash = row.get("commit_hash", "")
        message = row.get("commit_message") or ""

        # R3 revert / R4 merge
        if is_revert_message(message) or commit_hash in inp.merge_hashes:
            continue
        # R2 bug-fix 关键词（复用 SZZ 同一套规则）
        decision = classify_message(message, is_merge=False)
        if decision.is_candidate or commit_hash in inp.bugfix_candidate_hashes:
            continue
        # R5/R8 已被 SZZ 追溯
        if commit_hash in inp.inducing_hashes:
            continue
        # R6 至少一个源码文件
        if commit_hash not in inp.source_file_hashes:
            continue
        # R7 修改规模
        added = int(inp.added_by_hash.get(commit_hash, 0) or 0)
        deleted = int(inp.deleted_by_hash.get(commit_hash, 0) or 0)
        n_files = int(inp.files_by_hash.get(commit_hash, 0) or 0)
        changed = added + deleted
        if changed <= 0 or changed > max_changed_lines:
            continue
        if n_files > max_files:
            continue

        flag = FLAG_HIGH if inp.szz_artifacts_present else FLAG_NORMAL
        candidates.append({
            "project": inp.project_key,
            "project_id": inp.project_id,
            "commit_id": row.get("id", ""),
            "commit_hash": commit_hash,
            "commit_time": str(row.get("commit_time") or ""),
            "commit_message": " ".join(message.split())[:300],
            "la": added,
            "ld": deleted,
            "changed_files": n_files,
            "changed_lines": changed,
            "szz_artifacts_present": int(inp.szz_artifacts_present),
            "negative_flag": flag,
            "review_result": "",
            "review_note": "",
        })
    return candidates


def _load_hashes_from_csv(
    path: Path,
    column: str,
    flag_column: Optional[str] = None,
    flag_value: str = "1",
) -> Set[str]:
    if not Path(path).exists():
        return set()
    hashes = set()
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            # 全量明细 CSV（含标志列）时只取标志命中的行；无标志列则视为候选清单
            if flag_column and flag_column in row:
                if str(row.get(flag_column) or "").strip() != flag_value:
                    continue
            value = (row.get(column) or "").strip()
            if value:
                hashes.add(value)
    return hashes


def collect_inputs_for_project(
    conn,
    project_id: int,
    project_key: str,
    *,
    szz_dir: Optional[Path] = None,
) -> NegativeCandidateInput:
    """从 DB + SZZ 产物目录组装筛选输入。"""
    from app.szz.git_szz import merge_commit_shas, open_repo

    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, commit_hash, commit_message, commit_time, "
            "added_lines, deleted_lines, changed_files, defect_label, label_source "
            "FROM commit_info WHERE project_id = %s AND is_deleted = 0 "
            "ORDER BY commit_time ASC",
            (project_id,),
        )
        commit_rows = list(cur.fetchall())
        cur.execute(
            "SELECT ci.commit_hash AS h, "
            "SUM(CASE WHEN cf.diff_text IS NOT NULL AND cf.diff_text != '' "
            "         THEN 1 ELSE 0 END) AS textual "
            "FROM commit_info ci JOIN commit_file cf ON cf.commit_id = ci.id "
            "WHERE ci.project_id = %s AND ci.is_deleted = 0 "
            "GROUP BY ci.id",
            (project_id,),
        )
        file_rows = {r["h"]: int(r["textual"] or 0) for r in cur.fetchall()}

    # 源码文件判定：扩展名属于 SZZ 白名单的 commit
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT ci.commit_hash AS h "
            "FROM commit_info ci JOIN commit_file cf ON cf.commit_id = ci.id "
            "WHERE ci.project_id = %s AND ci.is_deleted = 0",
            (project_id,),
        )

    # 源码文件判定：扩展名属于常见源码白名单的 commit
    source_hashes = set()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ci.commit_hash AS h, cf.new_file_path AS np, "
            "cf.old_file_path AS op, cf.file_name AS fn "
            "FROM commit_info ci JOIN commit_file cf ON cf.commit_id = ci.id "
            "WHERE ci.project_id = %s AND ci.is_deleted = 0",
            (project_id,),
        )
        for r in cur.fetchall():
            path = (r.get("np") or r.get("op") or r.get("fn") or "").lower()
            ext = path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
            if ext in {"java", "kt", "kts", "scala", "py", "js", "ts", "vue",
                       "c", "cpp", "cc", "h", "hpp", "cs", "go", "rs"}:
                source_hashes.add(r["h"])

    # SZZ 产物（可缺失）
    szz_dir = Path(szz_dir) if szz_dir else (
        Path(__import__("app.core.config", fromlist=["BASE_DIR"]).BASE_DIR)
        / "results" / "szz" / project_key
    )
    inducing = _load_hashes_from_csv(szz_dir / "inducing_candidates.csv",
                                     "inducing_commit_hash")
    bugfix = _load_hashes_from_csv(szz_dir / "bugfix_candidates.csv",
                                   "commit_hash",
                                   flag_column="is_bugfix_candidate")
    szz_present = (szz_dir / "report.json").exists()

    # merge 集合：优先从本地仓库读取；仓库不可用时退化为空集合
    local_path = None
    with conn.cursor() as cur:
        cur.execute("SELECT local_path FROM project WHERE id = %s", (project_id,))
        row = cur.fetchone()
        local_path = row.get("local_path") if row else None
    merge_hashes: Set[str] = set()
    if local_path:
        from app.git.git_utils import resolve_repo_dir

        try:
            repo = open_repo(resolve_repo_dir(local_path))
            merge_hashes = merge_commit_shas(repo)
            repo.close()
        except Exception as e:  # noqa: BLE001
            logger.warning("[%s] merge set unavailable: %s", project_key, e)

    added_by = {r["commit_hash"]: int(r.get("added_lines") or 0) for r in commit_rows}
    deleted_by = {r["commit_hash"]: int(r.get("deleted_lines") or 0) for r in commit_rows}
    files_by = {
        r["commit_hash"]: int(r.get("changed_files") or 0)
        or int(file_rows.get(r["commit_hash"], 0))
        for r in commit_rows
    }
    # 无 commit_file 行的 commit files=0：R6 会把它们排除（视为无源码变更）

    return NegativeCandidateInput(
        project_key=project_key,
        project_id=project_id,
        commit_rows=commit_rows,
        source_file_hashes=source_hashes,
        merge_hashes=merge_hashes,
        inducing_hashes=inducing,
        bugfix_candidate_hashes=bugfix,
        szz_artifacts_present=szz_present,
        added_by_hash=added_by,
        deleted_by_hash=deleted_by,
        files_by_hash=files_by,
    )


def write_negative_csv(rows: List[dict], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=NEGATIVE_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    logger.info("negative candidates written: %s (rows=%d)", path, len(rows))
    return path
