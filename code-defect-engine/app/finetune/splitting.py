"""70 / 15 / 15 分层划分（stratified，random_state=42，可复现）。"""

import json
from dataclasses import dataclass
from typing import Dict, List

from sklearn.model_selection import train_test_split

from app.core.logger import get_logger
from app.finetune.finetune_config import (
    RANDOM_STATE,
    SPLIT_JSON,
    TEST_RATIO,
    VAL_RATIO,
)

logger = get_logger(__name__)


@dataclass
class SplitResult:
    train: List  # List[CommitSample]
    val: List
    test: List

    def counts(self) -> Dict[str, Dict[str, int]]:
        def part(samples):
            pos = sum(1 for s in samples if s.label == 1)
            return {"total": len(samples), "positive": pos, "negative": len(samples) - pos}

        return {
            "train": part(self.train),
            "val": part(self.val),
            "test": part(self.test),
        }


def stratified_split(
    samples: List,
    val_ratio: float = VAL_RATIO,
    test_ratio: float = TEST_RATIO,
    seed: int = RANDOM_STATE,
) -> SplitResult:
    """两次 train_test_split，保证 test 占比 test_ratio、val 在剩余中占比还原。

    例：test=15%，剩余 85% 中再取 val = 0.15/0.85 ≈ 17.65%，
    最终 train/val/test ≈ 70/15/15，两次均按 label 分层。
    """
    if not samples:
        raise ValueError("样本为空，无法划分")

    labels = [s.label for s in samples]
    n_pos = sum(1 for x in labels if x == 1)
    if n_pos == 0 or n_pos == len(labels):
        raise ValueError(
            "样本只含单一类别，无法分层划分（需要同时包含正常/缺陷样本）"
        )

    train_val, test = train_test_split(
        samples,
        test_size=test_ratio,
        random_state=seed,
        stratify=labels,
    )
    tv_labels = [s.label for s in train_val]
    relative_val = val_ratio / (1.0 - test_ratio)
    train, val = train_test_split(
        train_val,
        test_size=relative_val,
        random_state=seed,
        stratify=tv_labels,
    )

    result = SplitResult(train=train, val=val, test=test)
    logger.info("stratified split: %s", result.counts())
    return result


def save_split(result: SplitResult, path=None) -> None:
    """把各集 commit_id 落盘，保证训练 / 评估使用同一划分。"""
    path = path or SPLIT_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        name: [s.commit_id for s in getattr(result, name)]
        for name in ("train", "val", "test")
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    logger.info("split written: %s", path)


def format_split_report(result: SplitResult) -> str:
    c = result.counts()
    lines = ["dataset split (train/val/test ≈ 70/15/15, stratified):"]
    for name in ("train", "val", "test"):
        p = c[name]
        ratio = f"{p['positive'] / p['total']:.2%}" if p["total"] else "-"
        lines.append(
            f"  {name:5s}: total={p['total']:3d}  positive={p['positive']:3d}  "
            f"negative={p['negative']:3d}  defect_ratio={ratio}"
        )
    return "\n".join(lines)
