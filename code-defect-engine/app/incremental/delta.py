"""dataset_delta 计算 + 旧样本回放混合（防灾难性遗忘）。

dataset_vXXX 是全量快照模型（新版本包含旧样本 + 新增样本），delta 定义：
    new_samples      新数据集相对基线数据集【新增】的 commit_id
    removed_samples  基线有而新数据集没有的 commit_id
    updated_labels   两版都有但 label 变化的样本（标签保护规则下通常为空，
                     仅作审计记录，绝不静默改写）

回放（REPLAY_RATIO，环境变量 INCREMENTAL_REPLAY_RATIO，默认 0.3）：
    混合集 = 全部 new_train + 按比例抽样的 old_train，
    replay_count = min(len(old_train), round(len(new_train) * r / (1 - r)))，
    即 r 表示【旧样本占混合集的目标比例】（r=0.3 → 70% 新 + 30% 旧）。
"""

import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from app.core.logger import get_logger
from app.dataset_versioning.builder import (
    DATASETS_ROOT,
    DatasetSample,
    load_dataset_version,
)

logger = get_logger(__name__)

REPLAY_RATIO_DEFAULT = float(os.getenv("INCREMENTAL_REPLAY_RATIO", "0.3"))


class IncrementalDataError(RuntimeError):
    """增量数据构建失败（版本缺失 / 数据非法等）。"""


@dataclass
class DatasetDelta:
    """两个数据集版本之间的差异（全量快照口径）。"""

    base_dataset_version: str
    new_dataset_version: str
    new_ids: List[int] = field(default_factory=list)
    removed_ids: List[int] = field(default_factory=list)
    updated_labels: List[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "base_dataset_version": self.base_dataset_version,
            "new_dataset_version": self.new_dataset_version,
            "new_samples": list(self.new_ids),
            "new_sample_count": len(self.new_ids),
            "removed_samples": list(self.removed_ids),
            "removed_sample_count": len(self.removed_ids),
            "updated_labels": list(self.updated_labels),
            "updated_label_count": len(self.updated_labels),
        }


def compute_dataset_delta(
    base_version: str,
    new_version: str,
    datasets_root: Path = DATASETS_ROOT,
) -> DatasetDelta:
    """对比两个数据集版本的 samples.json，产出 delta。"""
    base_samples = load_dataset_version(base_version, datasets_root)
    new_samples = load_dataset_version(new_version, datasets_root)
    base_by_id = {int(s.commit_id): s for s in base_samples}
    new_by_id = {int(s.commit_id): s for s in new_samples}

    delta = DatasetDelta(
        base_dataset_version=base_version,
        new_dataset_version=new_version,
        new_ids=sorted(set(new_by_id) - set(base_by_id)),
        removed_ids=sorted(set(base_by_id) - set(new_by_id)),
    )
    for cid in sorted(set(base_by_id) & set(new_by_id)):
        old_label = int(base_by_id[cid].label)
        new_label = int(new_by_id[cid].label)
        if old_label != new_label:
            delta.updated_labels.append({
                "commit_id": cid,
                "old_label": old_label,
                "new_label": new_label,
            })
    logger.info(
        "dataset delta %s -> %s: new=%d removed=%d label_changed=%d",
        base_version, new_version,
        len(delta.new_ids), len(delta.removed_ids), len(delta.updated_labels),
    )
    return delta


def load_samples_by_version(
    version: str, datasets_root: Path = DATASETS_ROOT
) -> Dict[int, DatasetSample]:
    """读取数据集版本全部样本并按 commit_id 索引。"""
    samples = load_dataset_version(version, datasets_root)
    return {int(s.commit_id): s for s in samples}


def build_replay_mix(
    new_samples: list,
    old_samples: list,
    replay_ratio: float = REPLAY_RATIO_DEFAULT,
    seed: int = 42,
) -> tuple:
    """按 REPLAY_RATIO 混合新训练样本与抽样旧训练样本。

    返回 (mixed, replay_used)。old_samples 通常传【旧数据集的 train 段】
    （与 base 模型训练时同分布），绝不混入 old 的 val/test。
    """
    if not 0.0 <= replay_ratio < 1.0:
        raise IncrementalDataError(
            f"replay_ratio 必须在 [0, 1) 内：{replay_ratio}"
        )
    if not new_samples:
        raise IncrementalDataError("新增训练样本为空，增量训练无意义")
    if replay_ratio <= 0.0 or not old_samples:
        return list(new_samples), 0

    replay_count = min(
        len(old_samples),
        round(len(new_samples) * replay_ratio / max(1e-9, 1.0 - replay_ratio)),
    )
    rng = random.Random(seed)
    replay_used = rng.sample(list(old_samples), replay_count)
    mixed = list(new_samples) + list(replay_used)
    logger.info(
        "replay mix: new=%d old_replay=%d (ratio=%.2f) total=%d",
        len(new_samples), len(replay_used), replay_ratio, len(mixed),
    )
    return mixed, len(replay_used)


def shuffle_mix(samples: list, labels: np.ndarray, seed: int = 42) -> tuple:
    """确定性打乱混合集（partial_fit 每轮前调用）。"""
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(samples))
    return [samples[i] for i in order], labels[order]
