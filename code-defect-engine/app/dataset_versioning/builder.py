"""数据集版本构建器：data/datasets/dataset_vXXX（禁覆盖）。

每次构建产出（目录 dataset_vXXX/）：
    manifest.json      版本元信息（可追溯性核心）
    samples.json       全量样本（含被去重排除的样本，保证可追溯）
    labels.csv         扁平标签清单（人工可读）
    split.json         train/val/test 的 commit_id + 策略元数据
    statistics.json    分布统计

样本来源：统一样本宇宙（commit_info 已标注 + 15 维 JIT 特征 + 非空 CodeBERT 文本），
与五模型基线完全一致；重复样本（dup 组）标记后不进入 split。
"""

import csv
import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.core.config import BASE_DIR
from app.core.logger import get_logger
from app.dataset_versioning.dedup import assign_duplicate_groups
from app.dataset_versioning.splits import VALID_STRATEGIES, split_samples

logger = get_logger(__name__)

DATASETS_ROOT = Path(__import__("os").getenv(
    "DATASETS_ROOT", str(BASE_DIR / "data" / "datasets")
))
BUILDER_VERSION = "dataset-builder-v1"
CODEBERT_VERSION = "codebert-base-cls-v1"
FEATURE_VERSION_DEFAULT = "v1"

_VERSION_DIR_RE = re.compile(r"^dataset_v(\d{3,})$")
LABELS_FIELDS = [
    "commit_id", "commit_hash", "project_id", "project_key",
    "commit_time", "label", "label_source",
    "fingerprint", "duplicate_group", "duplicate_reason", "used_in_split",
]


class DatasetVersionError(RuntimeError):
    """数据集版本冲突 / 数据非法。"""


@dataclass
class DatasetSample:
    """版本化数据集的一条样本（兼容训练脚本所需字段）。"""

    commit_id: int
    commit_hash: str
    project_id: int
    project_key: str
    text: str
    label: int
    label_source: Optional[str]
    commit_time: Optional[str]
    jit: List[float] = field(default_factory=list)   # 15 维，顺序=FEATURE_NAMES
    fingerprint: str = ""
    duplicate_group: str = ""
    duplicate_reason: str = ""
    used_in_split: bool = True

    @property
    def commit_message(self):
        return None  # fingerprint 由 text 直接归一化

    @property
    def diff_text(self):
        return self.text

    def to_dict(self) -> dict:
        return asdict(self)


def load_samples_from_db() -> tuple:
    """从统一样本宇宙构建 DatasetSample 列表（标签只读，不写任何标签）。"""
    from app.finetune.data_source import connect_db
    from app.retrain.unified_data import load_unified_samples

    unified, report, audit = load_unified_samples()

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, project_key FROM project WHERE is_deleted = 0")
            key_by_pid = {int(r["id"]): r["project_key"] for r in cur.fetchall()}
    finally:
        conn.close()

    samples = [
        DatasetSample(
            commit_id=u.commit_id,
            commit_hash=u.commit_hash,
            project_id=u.project_id,
            project_key=key_by_pid.get(u.project_id, f"pid_{u.project_id}"),
            text=u.text,
            label=int(u.label),
            label_source=u.label_source,
            commit_time=u.commit_time,
            jit=[float(x) for x in u.jit],
        )
        for u in unified
    ]
    return samples, report


def next_dataset_version(datasets_root: Path = DATASETS_ROOT,
                         explicit: Optional[str] = None) -> str:
    """显式版本直接返回（存在同名目录即拒绝）；否则自动递增。"""
    datasets_root = Path(datasets_root)
    if explicit:
        if not _VERSION_DIR_RE.fullmatch(explicit):
            raise DatasetVersionError(
                f"dataset 版本名非法：{explicit!r}（期望 dataset_v001 形式）"
            )
        if (datasets_root / explicit).exists():
            raise DatasetVersionError(
                f"数据集已存在，禁止覆盖：{datasets_root / explicit}"
            )
        return explicit
    max_v = 0
    if datasets_root.exists():
        for d in datasets_root.iterdir():
            m = _VERSION_DIR_RE.fullmatch(d.name)
            if m and d.is_dir():
                max_v = max(max_v, int(m.group(1)))
    return f"dataset_v{max_v + 1:03d}"


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(BASE_DIR),
            capture_output=True, text=True, timeout=10, check=True,
        )
        return out.stdout.strip()
    except Exception:  # noqa: BLE001 - 非 git 环境/超时不阻断构建
        return ""


def build_dataset(
    samples: List[DatasetSample],
    *,
    strategy: str = "STRATIFIED_RANDOM",
    seed: int = 42,
    val_ratio: float = 0.15,
    test_ratio: float = 0.15,
    holdout_projects: Optional[List[str]] = None,
    dataset_version: Optional[str] = None,
    datasets_root: Path = DATASETS_ROOT,
    feature_version: str = FEATURE_VERSION_DEFAULT,
) -> dict:
    """去重 → 划分 → 落盘（新目录，绝不覆盖）；返回 manifest。"""
    if not samples:
        raise DatasetVersionError("样本为空，拒绝构建数据集")

    datasets_root = Path(datasets_root)
    version = next_dataset_version(datasets_root, dataset_version)
    target = datasets_root / version
    if target.exists():  # 双保险
        raise DatasetVersionError(f"数据集已存在，禁止覆盖：{target}")

    # 1) 去重
    dedup = assign_duplicate_groups(samples)
    dup_ids = set(dedup.duplicate_ids)
    for s in samples:
        cid = int(s.commit_id)
        s.fingerprint = dedup.fingerprint_by_id.get(cid, "")
        s.duplicate_group = dedup.group_by_id.get(cid, "")
        s.duplicate_reason = dedup.reason_by_id.get(cid, "")
        s.used_in_split = cid not in dup_ids

    usable = [s for s in samples if s.used_in_split and s.text.strip()]
    logger.info(
        "dedup: total=%d duplicates=%d usable=%d groups=%d",
        len(samples), len(dup_ids), len(usable), dedup.group_count,
    )

    # 2) 划分（策略内部自校验：无交集 / 两类俱全 / 防泄漏）
    split = split_samples(
        usable,
        strategy=strategy,
        val_ratio=val_ratio,
        test_ratio=test_ratio,
        seed=seed,
        holdout_projects=holdout_projects,
    )

    # 3) 统计
    def dist(part):
        pos = sum(1 for s in part if s.label == 1)
        return {"total": len(part), "positive": pos, "negative": len(part) - pos}

    label_sources: Dict[str, int] = {}
    project_counts: Dict[str, int] = {}
    for s in samples:
        src = s.label_source or "NULL"
        label_sources[src] = label_sources.get(src, 0) + 1
        project_counts[s.project_key] = project_counts.get(s.project_key, 0) + 1

    statistics = {
        "total_samples": len(samples),
        "duplicate_excluded": len(dup_ids),
        "duplicate_groups": dedup.group_count,
        "usable_for_split": len(usable),
        "label_distribution": {
            "positive": sum(1 for s in samples if s.label == 1),
            "negative": sum(1 for s in samples if s.label == 0),
        },
        "label_sources": label_sources,
        "projects": project_counts,
        "split": split.counts(),
    }

    # 4) manifest
    manifest = {
        "dataset_version": version,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "projects": sorted(project_counts.keys()),
        "sample_count": len(samples),
        "positive_count": statistics["label_distribution"]["positive"],
        "negative_count": statistics["label_distribution"]["negative"],
        "duplicate_excluded": len(dup_ids),
        "label_sources": label_sources,
        "feature_version": feature_version,
        "codebert_version": CODEBERT_VERSION,
        "git_commit": _git_commit(),
        "builder_version": BUILDER_VERSION,
        "split": {
            "strategy": split.strategy,
            "seed": seed,
            "val_ratio": val_ratio,
            "test_ratio": test_ratio,
            **split.metadata,
        },
    }

    # 5) 落盘
    target.mkdir(parents=True, exist_ok=False)
    try:
        _dump_json(target / "manifest.json", manifest)
        _dump_json(target / "samples.json", {
            "dataset_version": version,
            "samples": [s.to_dict() for s in samples],
        })
        _dump_json(target / "split.json", {
            "dataset_version": version,
            "strategy": split.strategy,
            "metadata": split.metadata,
            "train": [int(s.commit_id) for s in split.train],
            "val": [int(s.commit_id) for s in split.val],
            "test": [int(s.commit_id) for s in split.test],
        })
        _dump_json(target / "statistics.json", statistics)
        with open(target / "labels.csv", "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=LABELS_FIELDS, extrasaction="ignore")
            writer.writeheader()
            for s in samples:
                writer.writerow({
                    "commit_id": s.commit_id,
                    "commit_hash": s.commit_hash,
                    "project_id": s.project_id,
                    "project_key": s.project_key,
                    "commit_time": s.commit_time or "",
                    "label": s.label,
                    "label_source": s.label_source or "",
                    "fingerprint": s.fingerprint,
                    "duplicate_group": s.duplicate_group,
                    "duplicate_reason": s.duplicate_reason,
                    "used_in_split": int(s.used_in_split),
                })
    except Exception:
        # 写入失败不留下半成品版本目录
        import shutil
        shutil.rmtree(target, ignore_errors=True)
        raise

    logger.info("dataset built: %s (%s)", target, split.strategy)
    return {"manifest": manifest, "target": target, "split": split,
            "statistics": statistics}


def _dump_json(path: Path, payload) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


def load_dataset_version(version: str, datasets_root: Path = DATASETS_ROOT
                         ) -> List[DatasetSample]:
    """读取 dataset_vXXX 的 samples.json（训练脚本离线复用，不访问 DB）。"""
    path = Path(datasets_root) / version / "samples.json"
    if not path.exists():
        raise FileNotFoundError(f"数据集不存在：{path}")
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    return [DatasetSample(**s) for s in payload["samples"]]


def load_split_ids(version: str, datasets_root: Path = DATASETS_ROOT) -> Dict[str, List[int]]:
    path = Path(datasets_root) / version / "split.json"
    if not path.exists():
        raise FileNotFoundError(f"split 不存在：{path}")
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    return {k: payload[k] for k in ("train", "val", "test")}
