"""训练集划分升级：STRATIFIED_RANDOM / TIME_BASED / PROJECT_HOLDOUT。

硬约束（三个策略一致）：
    - train / val / test 三集两两无交集，并集恰好覆盖全部输入样本；
    - test 不允许任何形式泄漏进训练侧；
    - 每个集合必须同时包含正负样本（单一类别直接报错，绝不静默）；
    - PROJECT_HOLDOUT：holdout 项目样本只能出现在 test，绝不进入 train/val。

旧 64 条固定 split（STRATIFIED_70_15_15 seed=42，data/finetune/splits.json）
继续由 app/finetune/splitting.py 提供，本模块只服务新的大数据集。
"""

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from sklearn.model_selection import train_test_split

from app.core.logger import get_logger

logger = get_logger(__name__)

STRATEGY_STRATIFIED = "STRATIFIED_RANDOM"
STRATEGY_TIME = "TIME_BASED"
STRATEGY_HOLDOUT = "PROJECT_HOLDOUT"
VALID_STRATEGIES = (STRATEGY_STRATIFIED, STRATEGY_TIME, STRATEGY_HOLDOUT)


class SplitError(ValueError):
    """划分失败（单一类别 / 覆盖不全 / 时间倒挂等）。"""


@dataclass
class SplitOutput:
    strategy: str
    train: List = field(default_factory=list)
    val: List = field(default_factory=list)
    test: List = field(default_factory=list)
    metadata: Dict = field(default_factory=dict)

    def ids(self) -> Dict[str, List[int]]:
        return {
            name: [int(s.commit_id) for s in getattr(self, name)]
            for name in ("train", "val", "test")
        }

    def counts(self) -> Dict[str, Dict[str, int]]:
        def part(samples):
            pos = sum(1 for s in samples if int(s.label) == 1)
            return {
                "total": len(samples), "positive": pos,
                "negative": len(samples) - pos,
            }

        return {name: part(getattr(self, name))
                for name in ("train", "val", "test")}

    def assert_valid(self, expected_ids: Optional[Set[int]] = None) -> None:
        """无交集 + 全覆盖 + 每集两类俱全 + 时间/项目防泄漏。"""
        train_ids = {int(s.commit_id) for s in self.train}
        val_ids = {int(s.commit_id) for s in self.val}
        test_ids = {int(s.commit_id) for s in self.test}
        if train_ids & val_ids or train_ids & test_ids or val_ids & test_ids:
            raise SplitError("split 泄漏：train/val/test 存在交集")
        covered = train_ids | val_ids | test_ids
        if expected_ids is not None and covered != expected_ids:
            missing = sorted(expected_ids - covered)
            raise SplitError(
                f"split 覆盖不全：{len(missing)} 个样本未进入任何集合"
            )

        for name in ("train", "val", "test"):
            samples = getattr(self, name)
            pos = sum(1 for s in samples if int(s.label) == 1)
            neg = len(samples) - pos
            if pos == 0 or neg == 0:
                raise SplitError(
                    f"{name} 集单一类别（positive={pos}, negative={neg}），拒绝划分"
                )

        if self.strategy == STRATEGY_TIME:
            def max_time(samples):
                ts = [str(s.commit_time) for s in samples
                      if (s.commit_time or "").strip()]
                return max(ts) if ts else ""

            def min_time(samples):
                ts = [str(s.commit_time) for s in samples
                      if (s.commit_time or "").strip()]
                return min(ts) if ts else ""

            # 无时间样本被排到 ordered 尾部（只能落在 val/test），校验时跳过
            if max_time(self.train) > min_time(self.val) \
                    or max_time(self.val) > min_time(self.test):
                raise SplitError("TIME_BASED 泄漏：时间边界倒挂")

        if self.strategy == STRATEGY_HOLDOUT:
            holdout: Set[str] = set(self.metadata.get("holdout_projects", []))
            leaked = [
                int(s.commit_id) for part in (self.train, self.val)
                for s in part if getattr(s, "project_key", "") in holdout
            ]
            if leaked:
                raise SplitError(
                    f"PROJECT_HOLDOUT 泄漏：holdout 项目样本进入训练侧 {leaked[:10]}"
                )


def _assert_two_classes(samples, part: str) -> None:
    pos = sum(1 for s in samples if int(s.label) == 1)
    if pos == 0 or pos == len(samples):
        raise SplitError(f"{part} 只含单一类别，无法分层")


def split_stratified(samples: List, *, val_ratio: float, test_ratio: float,
                     seed: int) -> SplitOutput:
    """分层随机划分（两阶段 train_test_split，与旧版同型但参数开放）。"""
    _assert_two_classes(samples, "dataset")
    labels = [int(s.label) for s in samples]
    train_val, test = train_test_split(
        samples, test_size=test_ratio, random_state=seed, stratify=labels
    )
    tv_labels = [int(s.label) for s in train_val]
    relative_val = val_ratio / max(1e-9, (1.0 - test_ratio))
    train, val = train_test_split(
        train_val, test_size=relative_val, random_state=seed,
        stratify=tv_labels,
    )
    out = SplitOutput(
        strategy=STRATEGY_STRATIFIED, train=train, val=val, test=test,
        metadata={"seed": seed, "val_ratio": val_ratio, "test_ratio": test_ratio},
    )
    out.assert_valid(expected_ids={int(s.commit_id) for s in samples})
    logger.info("stratified-random split: %s", out.counts())
    return out


def split_time_based(samples: List, *, val_ratio: float, test_ratio: float,
                     seed: int) -> SplitOutput:
    """按 commit_time 升序切分：最早的 (1-test-val) 训练 → 次之验证 → 最新测试。

    剩余样本（无时间）参与前随机打散；seed 仅用于稳定无时间样本的次序。
    """
    _assert_two_classes(samples, "dataset")
    rng = random.Random(seed)
    undated = [s for s in samples if not (s.commit_time or "").strip()]
    dated = [s for s in samples if (s.commit_time or "").strip()]
    rng.shuffle(undated)
    ordered = sorted(dated, key=lambda s: str(s.commit_time)) + undated

    n = len(ordered)
    n_test = max(1, int(round(n * test_ratio)))
    n_val = max(1, int(round(n * val_ratio)))
    test = ordered[n - n_test:]
    val = ordered[n - n_test - n_val: n - n_test]
    train = ordered[: n - n_test - n_val]
    if not train:
        raise SplitError("TIME_BASED 划分后 train 为空，样本量不足")

    out = SplitOutput(
        strategy=STRATEGY_TIME, train=train, val=val, test=test,
        metadata={
            "seed": seed, "val_ratio": val_ratio, "test_ratio": test_ratio,
            "time_order": "commit_time ASC (oldest->train, newest->test)",
        },
    )
    out.assert_valid(expected_ids={int(s.commit_id) for s in samples})
    logger.info("time-based split: %s", out.counts())
    return out


def split_project_holdout(samples: List, *, holdout_projects: List[str],
                          val_ratio: float, test_ratio: float, seed: int
                          ) -> SplitOutput:
    """跨项目泛化验证：holdout 项目全部样本 = test，其余项目分层 train/val。"""
    holdout = {p.strip() for p in holdout_projects if p and p.strip()}
    if not holdout:
        raise SplitError("PROJECT_HOLDOUT 必须提供至少一个 holdout 项目")
    test = [s for s in samples if getattr(s, "project_key", "") in holdout]
    rest = [s for s in samples if getattr(s, "project_key", "") not in holdout]
    if not test:
        raise SplitError(f"holdout 项目在样本中不存在：{sorted(holdout)}")
    if not rest:
        raise SplitError("除 holdout 外没有其余项目样本，无法构建 train/val")
    _assert_two_classes(test, "holdout test")
    _assert_two_classes(rest, "remaining projects")

    # val_ratio 相对整体：按实际 holdout 占比换算为 rest 内部占比
    holdout_frac = len(test) / float(len(samples))
    relative_val = val_ratio / max(1e-9, (1.0 - holdout_frac))
    labels = [int(s.label) for s in rest]
    train, val = train_test_split(
        rest, test_size=relative_val, random_state=seed, stratify=labels
    )

    out = SplitOutput(
        strategy=STRATEGY_HOLDOUT, train=train, val=val, test=test,
        metadata={
            "seed": seed, "val_ratio": val_ratio, "test_ratio": test_ratio,
            "holdout_projects": sorted(holdout),
            "holdout_fraction": round(holdout_frac, 4),
        },
    )
    out.assert_valid(expected_ids={int(s.commit_id) for s in samples})
    logger.info("project-holdout split: %s", out.counts())
    return out


def split_samples(
    samples: List,
    *,
    strategy: str = STRATEGY_STRATIFIED,
    val_ratio: float = 0.15,
    test_ratio: float = 0.15,
    seed: int = 42,
    holdout_projects: Optional[List[str]] = None,
) -> SplitOutput:
    """按策略分发；strategy 大小写不敏感，连字符等价下划线。"""
    key = (strategy or "").strip().upper().replace("-", "_")
    if key == STRATEGY_STRATIFIED:
        return split_stratified(samples, val_ratio=val_ratio,
                                test_ratio=test_ratio, seed=seed)
    if key == STRATEGY_TIME:
        return split_time_based(samples, val_ratio=val_ratio,
                                test_ratio=test_ratio, seed=seed)
    if key == STRATEGY_HOLDOUT:
        return split_project_holdout(
            samples, holdout_projects=holdout_projects or [],
            val_ratio=val_ratio, test_ratio=test_ratio, seed=seed,
        )
    raise SplitError(
        f"未知 split 策略：{strategy!r}（可选 {', '.join(VALID_STRATEGIES)}）"
    )
