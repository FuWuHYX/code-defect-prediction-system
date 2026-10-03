"""SZZ 计算缓存（data/szz/）：避免重复执行 git diff / git blame。

缓存键包含：仓库标识 + fix/parent commit hash + 文件路径，
跨项目绝不串用；--force-refresh 时跳过读取但仍回写新结果。
单文件损坏（JSON 不可解析 / 结构缺失）按 miss 处理并自动重建。
"""

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from app.core.logger import get_logger
from app.szz.szz_config import SZZ_BLAME_CACHE_DIR, SZZ_DIFF_CACHE_DIR
from app.szz.git_szz import BlameRecord, DeletedLine, FileChange

logger = get_logger(__name__)


@dataclass
class CacheStats:
    diff_hit: int = 0
    diff_miss: int = 0
    blame_hit: int = 0
    blame_miss: int = 0
    corrupt_rebuilt: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class SzzCache:
    repo_key: str
    force_refresh: bool = False
    stats: CacheStats = field(default_factory=CacheStats)

    # ---- 路径 ----
    def _diff_path(self, fix_sha: str) -> Path:
        return SZZ_DIFF_CACHE_DIR / self.repo_key / f"{fix_sha}.json"

    def _blame_path(self, parent_sha: str, file_path: str,
                    variant: str = "") -> Path:
        path_hash = hashlib.sha1(file_path.encode("utf-8")).hexdigest()[:16]
        # variant 隔离不同 blame 算法（-w / -M 开关）的结果，防止旧缓存串用
        suffix = f"__{variant}" if variant else ""
        return (
            SZZ_BLAME_CACHE_DIR / self.repo_key
            / f"{parent_sha}__{path_hash}{suffix}.json"
        )

    @staticmethod
    def _blame_variant(ignore_whitespace: bool, detect_moves: bool) -> str:
        return f"w{int(bool(ignore_whitespace))}m{int(bool(detect_moves))}"

    @staticmethod
    def _read_json(path: Path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None

    @staticmethod
    def _write_json(path: Path, data) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 唯一临时名：并发写同一 key 时不共用 tmp，避免互相截断产生损坏文件
        tmp = path.with_name(f".{path.stem}.{uuid.uuid4().hex}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        tmp.replace(path)

    # ---- Diff ----
    def load_diff(self, fix_sha: str) -> Optional[dict]:
        path = self._diff_path(fix_sha)
        if self.force_refresh or not path.exists():
            self.stats.diff_miss += 1
            return None
        data = self._read_json(path)
        if data is None or "files" not in data:
            self.stats.corrupt_rebuilt += 1
            path.unlink(missing_ok=True)
            self.stats.diff_miss += 1
            return None
        self.stats.diff_hit += 1
        return data

    def store_diff(self, fix_sha: str, parent_sha: str,
                   changes: List[FileChange]) -> None:
        self._write_json(self._diff_path(fix_sha), {
            "fix_commit": fix_sha,
            "parent_commit": parent_sha,
            "files": [
                {
                    "old_path": c.old_path,
                    "new_path": c.new_path,
                    "change_type": c.change_type,
                    "is_binary": c.is_binary,
                    "deleted": [asdict(d) for d in c.deleted],
                }
                for c in changes
            ],
        })

    @staticmethod
    def changes_from_dict(data: dict) -> List[FileChange]:
        return [
            FileChange(
                old_path=f.get("old_path"),
                new_path=f.get("new_path"),
                change_type=f["change_type"],
                is_binary=bool(f.get("is_binary", False)),
                deleted=[DeletedLine(**d) for d in f.get("deleted", [])],
            )
            for f in data["files"]
        ]

    # ---- Blame ----
    def load_blame(
        self, parent_sha: str, file_path: str,
        *, ignore_whitespace: bool = True, detect_moves: bool = True,
    ) -> Optional[Dict[int, BlameRecord]]:
        path = self._blame_path(
            parent_sha, file_path,
            self._blame_variant(ignore_whitespace, detect_moves))
        if self.force_refresh or not path.exists():
            self.stats.blame_miss += 1
            return None
        data = self._read_json(path)
        if not isinstance(data, dict) or "lines" not in data:
            self.stats.corrupt_rebuilt += 1
            path.unlink(missing_ok=True)
            self.stats.blame_miss += 1
            return None
        try:
            records = {
                int(k): BlameRecord(**v) for k, v in data["lines"].items()
            }
        except (TypeError, KeyError, ValueError):
            self.stats.corrupt_rebuilt += 1
            path.unlink(missing_ok=True)
            self.stats.blame_miss += 1
            return None
        self.stats.blame_hit += 1
        return records

    def store_blame(
        self, parent_sha: str, file_path: str, records: Dict[int, BlameRecord],
        *, ignore_whitespace: bool = True, detect_moves: bool = True,
    ) -> None:
        path = self._blame_path(
            parent_sha, file_path,
            self._blame_variant(ignore_whitespace, detect_moves))
        self._write_json(path, {
            "parent_commit": parent_sha,
            "file_path": file_path,
            "ignore_whitespace": ignore_whitespace,
            "detect_moves": detect_moves,
            "lines": {str(r.line): asdict(r) for r in records.values()},
        })


def make_repo_key(repo_dir) -> str:
    """仓库缓存命名空间：绝对路径 hash 前 12 位（跨项目隔离）。"""
    resolved = str(Path(repo_dir).resolve())
    return hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:12]
