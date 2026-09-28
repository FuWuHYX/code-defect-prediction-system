"""dataset_vXXX → CodeBERT 微调样本（CommitSample）加载器。

职责：
    - 读取 data/datasets/dataset_vXXX/{samples.json, split.json}（离线，不访问 DB）；
    - 把 DatasetSample 映射为训练侧统一入口 CommitSample
      （CommitTorchDataset 只依赖 text / label / commit_id 三个字段）；
    - 严格按 split.json 固化 id 分组 train/val/test，禁止重新划分；
    - 只取 used_in_split=True 的样本（重复样本已在构建期排除出 split），
      若 split id 与样本集合不一致直接报错，防止静默错位。

旧的 data/finetune/commit_dataset.json + stratified_split 路径保持不变，
用于复现原始 64 条固定实验（STRATIFIED_70_15_15 seed=42）。
"""

from pathlib import Path
from typing import Dict, List, Tuple

from app.core.logger import get_logger
from app.dataset_versioning.builder import (
    DATASETS_ROOT,
    DatasetSample,
    load_dataset_version,
)
from app.finetune.data_source import CommitSample

logger = get_logger(__name__)

# diff_source 取值：标记样本来自版本化数据集目录（区别于 db / git / none）
DIFF_SOURCE_DATASET = "dataset"


class DatasetSplitError(RuntimeError):
    """dataset_vXXX 样本与 split.json 不一致 / 段非法。"""


def dataset_sample_to_commit_sample(s: DatasetSample) -> CommitSample:
    """DatasetSample → 训练侧 CommitSample（全部 dataclass 字段显式补默认值）。"""
    return CommitSample(
        commit_id=int(s.commit_id),
        commit_hash=s.commit_hash,
        project_id=int(s.project_id),
        text=s.text,
        label=int(s.label),
        commit_time=s.commit_time,
        label_source=s.label_source,
        diff_source=DIFF_SOURCE_DATASET,
        used_files=0,
        skipped_binary=0,
        skipped_path=0,
        truncated=False,
        text_chars=len(s.text),
    )


def load_finetune_from_dataset_version(
    version: str,
    datasets_root: Path = DATASETS_ROOT,
) -> Tuple[List[CommitSample], List[CommitSample], List[CommitSample], Dict]:
    """按固化 split 返回 (train, val, test, split_meta)。

    split_meta 含 strategy / seed / metadata，供训练产物与日志追溯。
    """
    samples = load_dataset_version(version, datasets_root)
    by_id = {int(s.commit_id): s for s in samples}

    split_path = Path(datasets_root) / version / "split.json"
    import json

    with open(split_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    split_meta = {
        "strategy": payload.get("strategy", ""),
        "seed": payload.get("metadata", {}).get("seed"),
        "metadata": payload.get("metadata", {}),
    }

    groups: Dict[str, List[CommitSample]] = {}
    for part in ("train", "val", "test"):
        ids = [int(i) for i in payload.get(part, [])]
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise DatasetSplitError(
                f"{version} split.json 的 {part} 段引用了不存在的样本 "
                f"（缺 {len(missing)} 条，如 {missing[:5]}）"
            )
        groups[part] = [dataset_sample_to_commit_sample(by_id[i]) for i in ids]

    for part in ("train", "val", "test"):
        part_ids = [s.commit_id for s in groups[part]]
        if len(part_ids) != len(set(part_ids)):
            raise DatasetSplitError(f"{version} {part} 段存在重复 commit_id")
        labels = {s.label for s in groups[part]}
        if len(labels) < 2:
            raise DatasetSplitError(
                f"{version} {part} 段单一类别（labels={labels}），拒绝训练/评估"
            )

    # 段间无交集硬校验（防止 split.json 被人为改动后引入泄漏）
    seen: set = set()
    for part in ("train", "val", "test"):
        for cid in (s.commit_id for s in groups[part]):
            if cid in seen:
                raise DatasetSplitError(
                    f"{version} commit_id={cid} 出现在多个 split 段，拒绝训练"
                )
            seen.add(cid)

    logger.info(
        "dataset %s loaded: train=%d val=%d test=%d (strategy=%s)",
        version, len(groups["train"]), len(groups["val"]),
        len(groups["test"]), split_meta["strategy"],
    )
    return groups["train"], groups["val"], groups["test"], split_meta
