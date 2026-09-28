"""微调数据源：MySQL 只读 + 本地 Git 仓库兜底生成 Diff。

流程（对每条已标注 commit）：
    1. 从 commit_info 读取 defect_label / commit_message / project_id 等
       （排除 defect_label IS NULL 与 is_deleted=1，绝不写库）；
    2. 若 commit_file 中存在该 commit 的文本 diff（至少一行 diff_text 非空），
       直接使用数据库内容；
    3. 否则回退本地 Git 仓库（project.local_path + parse_commit_diff）生成；
    4. 用 text_builder 构建 [COMMIT][FILE][DIFF] 训练文本。
"""

import json
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Tuple

import pymysql
from pymysql.cursors import DictCursor

from app.core.logger import get_logger
from app.finetune.finetune_config import DB_CONFIG, DATASET_JSON
from app.finetune.text_builder import FileDiffLike, build_commit_text
from app.git.diff_parser import DiffParseError, parse_commit_diff

logger = get_logger(__name__)


@dataclass
class CommitSample:
    commit_id: int
    commit_hash: str
    project_id: int
    text: str
    label: int
    commit_time: Optional[str]
    label_source: Optional[str]
    diff_source: str          # db / git / none
    used_files: int
    skipped_binary: int
    skipped_path: int
    truncated: bool
    text_chars: int


@dataclass
class DatasetReport:
    total_labeled: int = 0
    positive: int = 0
    negative: int = 0
    source_db: int = 0
    source_git: int = 0
    source_none: int = 0
    empty_text: int = 0
    truncated: int = 0
    projects: Dict[str, int] = None
    failures: List[str] = None

    def __post_init__(self):
        if self.projects is None:
            self.projects = {}
        if self.failures is None:
            self.failures = []


def connect_db():
    """建立只读 MySQL 连接（本模块所有 SQL 均为 SELECT）。"""
    cfg = dict(DB_CONFIG)
    cfg.pop("cursorclass", None)
    return pymysql.connect(cursorclass=DictCursor, **cfg)


def fetch_labeled_commits(conn) -> List[dict]:
    """读取全部已标注且未删除的 commit（0=正常，1=缺陷）。"""
    sql = (
        "SELECT id, project_id, commit_hash, commit_message, commit_time, "
        "defect_label, label_source "
        "FROM commit_info "
        "WHERE is_deleted = 0 AND defect_label IN (0, 1) "
        "ORDER BY id"
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        return list(cur.fetchall())


def fetch_project_local_path(conn, project_id: int) -> Optional[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT local_path FROM project WHERE id = %s", (project_id,)
        )
        row = cur.fetchone()
    return row["local_path"] if row else None


def fetch_commit_files(conn, commit_id: int) -> List[dict]:
    sql = (
        "SELECT old_file_path, new_file_path, file_name, change_type, diff_text "
        "FROM commit_file WHERE commit_id = %s ORDER BY id"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (commit_id,))
        return list(cur.fetchall())


def _db_rows_to_files(rows: List[dict]) -> List[FileDiffLike]:
    files: List[FileDiffLike] = []
    for r in rows:
        path = r.get("new_file_path") or r.get("old_file_path") or r.get("file_name")
        diff_text = r.get("diff_text")
        if diff_text is not None:
            diff_text = diff_text.strip() or None
        files.append(
            FileDiffLike(
                path=path or "unknown",
                change_type=r.get("change_type") or "MODIFY",
                diff_text=diff_text,
            )
        )
    return files


def _git_files(local_path: str, commit_hash: str) -> List[FileDiffLike]:
    """调用 Phase 1 已验证的 parse_commit_diff 走本地 Git 生成补丁。"""
    result = parse_commit_diff(local_path, commit_hash)
    files: List[FileDiffLike] = []
    for f in result.files:
        path = f.new_file_path or f.old_file_path or f.file_name or "unknown"
        files.append(
            FileDiffLike(
                path=path,
                change_type=f.change_type or "MODIFY",
                # CommitFileDiff.diff_text 为 None 即二进制文件
                diff_text=f.diff_text,
            )
        )
    return files


def _resolve_files(conn, commit: dict) -> Tuple[List[FileDiffLike], str]:
    """决定单条 commit 的文件 diff 来源：优先 DB，其次本地 Git。"""
    db_rows = fetch_commit_files(conn, commit["id"])
    db_textual = [r for r in db_rows if (r.get("diff_text") or "").strip()]
    if db_textual:
        return _db_rows_to_files(db_rows), "db"

    local_path = fetch_project_local_path(conn, commit["project_id"])
    if not local_path:
        raise DiffParseError(
            f"project_id={commit['project_id']} 未配置 local_path，无法 Git 兜底"
        )
    return _git_files(local_path, commit["commit_hash"]), "git"


def collect_dataset(write: bool = True) -> Tuple[List[CommitSample], DatasetReport]:
    """采集全部已标注样本；write=True 时落盘 JSON（含文本，供训练复用）。"""
    report = DatasetReport()
    samples: List[CommitSample] = []

    conn = connect_db()
    try:
        commits = fetch_labeled_commits(conn)
        report.total_labeled = len(commits)
        logger.info("labeled commits fetched from MySQL: %d", len(commits))

        for i, c in enumerate(commits, 1):
            label = int(c["defect_label"])
            report.positive += label
            report.negative += 1 - label
            pid = str(c["project_id"])
            report.projects[pid] = report.projects.get(pid, 0) + 1

            source = "none"
            try:
                files, source = _resolve_files(conn, c)
            except DiffParseError as e:
                report.failures.append(
                    f"commit_id={c['id']} hash={c['commit_hash']}: {e}"
                )
                files = []
            except Exception as e:  # noqa: BLE001 - 单条失败不影响整体采集
                report.failures.append(
                    f"commit_id={c['id']} hash={c['commit_hash']}: "
                    f"{type(e).__name__}: {e}"
                )
                files = []

            built = build_commit_text(c.get("commit_message") or "", files)

            if not built.text.strip():
                report.empty_text += 1
                source = "none"

            if source == "db":
                report.source_db += 1
            elif source == "git":
                report.source_git += 1
            else:
                report.source_none += 1
            if built.truncated:
                report.truncated += 1

            samples.append(
                CommitSample(
                    commit_id=int(c["id"]),
                    commit_hash=c["commit_hash"],
                    project_id=int(c["project_id"]),
                    text=built.text,
                    label=label,
                    commit_time=str(c["commit_time"]) if c.get("commit_time") else None,
                    label_source=c.get("label_source"),
                    diff_source=source,
                    used_files=built.used_files,
                    skipped_binary=built.skipped_binary,
                    skipped_path=built.skipped_path,
                    truncated=built.truncated,
                    text_chars=built.text_chars,
                )
            )

            if i % 10 == 0 or i == len(commits):
                logger.info("dataset progress: %d/%d", i, len(commits))
    finally:
        conn.close()

    if write:
        DATASET_JSON.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "report": asdict(report),
            "samples": [asdict(s) for s in samples],
        }
        with open(DATASET_JSON, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        logger.info("dataset written: %s (samples=%d)", DATASET_JSON, len(samples))

    return samples, report


def load_dataset_json(path=None) -> List[CommitSample]:
    """读取 prepare_dataset 落盘的样本，供训练脚本离线复用（不再访问 DB）。"""
    path = path or DATASET_JSON
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    return [CommitSample(**s) for s in payload["samples"]]


def fetch_single_commit(conn, commit_id: int) -> dict:
    """单 commit 推理：读取提交元信息（不要求已标注，label 可为 None）。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, project_id, commit_hash, commit_message, commit_time, "
            "defect_label FROM commit_info WHERE id = %s AND is_deleted = 0",
            (commit_id,),
        )
        row = cur.fetchone()
    if not row:
        raise ValueError(f"commit_id={commit_id} 不存在或已删除")
    return row


def build_single_commit_text(conn, commit_id: int) -> Tuple[CommitSample, dict]:
    """为单条 commit 构建文本（供 predict_commit.py），返回 (部分 sample 字段, 行)。"""
    row = fetch_single_commit(conn, commit_id)
    files, source = _resolve_files(conn, row)
    built = build_commit_text(row.get("commit_message") or "", files)
    if not built.text.strip():
        raise ValueError(
            f"commit_id={commit_id} 没有可用于预测的文本 Diff（source={source}）"
        )
    sample = CommitSample(
        commit_id=int(row["id"]),
        commit_hash=row["commit_hash"],
        project_id=int(row["project_id"]),
        text=built.text,
        label=int(row["defect_label"]) if row.get("defect_label") is not None else -1,
        commit_time=str(row["commit_time"]) if row.get("commit_time") else None,
        label_source=None,
        diff_source=source,
        used_files=built.used_files,
        skipped_binary=built.skipped_binary,
        skipped_path=built.skipped_path,
        truncated=built.truncated,
        text_chars=built.text_chars,
    )
    return sample, row
