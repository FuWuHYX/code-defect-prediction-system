"""训练数据集构建。

职责（Engine 侧，纯内存计算，不连接 MySQL）：
    1. 过滤 label=None 的样本（NULL 标签不参与训练）
    2. 缺失值 / NaN / Infinity 清洗（防止训练崩溃）
    3. 校验：样本量足够、同时存在正负样本
    4. 输出 X / y / 元信息

严禁把 commitId 等标识信息放入特征矩阵 —— X 只包含 FEATURE_NAMES 15 列。
"""

from dataclasses import dataclass, field
from typing import List

import numpy as np

from app.core.logger import get_logger
from app.schemas.model_schema import FEATURE_GROUPS, FEATURE_NAMES, TrainingSample

logger = get_logger(__name__)


class DatasetBuildError(Exception):
    """数据集构建失败（样本不足 / 单一类别等），消息直接面向调用方。"""


@dataclass
class Dataset:
    """清洗后的训练数据集。"""

    X: np.ndarray                      # shape (n, len(feature_names))
    y: np.ndarray                      # shape (n,) 取值 {0, 1}
    feature_names: List[str] = field(default_factory=lambda: list(FEATURE_NAMES))
    feature_group: str = "FUSION"      # CODE / HISTORY / FUSION
    total_received: int = 0            # Spring Boot 传入的原始样本数
    dropped_null_label: int = 0        # label=None 被剔除数
    dropped_invalid: int = 0           # 特征清洗后仍无效被剔除数
    sanitized_cells: int = 0           # NaN/Infinity 被替换为 0 的单元格数


def build_dataset(samples: List[TrainingSample],
                  feature_group: str = "FUSION") -> Dataset:
    """从原始样本列表构建可训练数据集。

    feature_group: CODE / HISTORY / FUSION（默认全 15 维），三组实验共用同一份
    清洗后的样本，仅特征列不同，保证对比实验的数据一致性。

    raises DatasetBuildError: 样本不足或只有单一类别时抛出，
        消息示例：训练失败：有效标注样本不足 / 训练失败：缺少正样本或负样本
    """
    group_key = (feature_group or "FUSION").upper()
    if group_key not in FEATURE_GROUPS:
        raise DatasetBuildError(
            f"训练失败：未知特征组 {feature_group}（可选 CODE/HISTORY/FUSION）"
        )
    group_features = FEATURE_GROUPS[group_key]
    col_index = {name: i for i, name in enumerate(FEATURE_NAMES)}

    total_received = len(samples)
    kept: List[TrainingSample] = []
    dropped_null = 0

    # 1. NULL 标签过滤：defect_label IS NULL 的 Commit 不参与训练
    for s in samples:
        if s.label is None:
            dropped_null += 1
            continue
        if s.label not in (0, 1):
            dropped_null += 1
            continue
        kept.append(s)

    if not kept:
        raise DatasetBuildError("训练失败：有效标注样本不足（无已标注Commit的特征数据）")

    # 2. 向量化 + NaN/Infinity 清洗：替换为 0 并计数，绝不因此崩溃
    raw = np.array([s.feature_vector() for s in kept], dtype=np.float64)
    sanitized = 0
    for row in raw:
        bad = ~np.isfinite(row)
        if bad.any():
            sanitized += int(bad.sum())
            row[bad] = 0.0

    # 3. 按特征组切片（列顺序与 FEATURE_GROUPS 定义一致）
    X = raw[:, [col_index[name] for name in group_features]]
    y = np.array([s.label for s in kept], dtype=np.int64)

    # 4. 类别校验：必须同时存在正负样本
    positives = int((y == 1).sum())
    negatives = int((y == 0).sum())
    if positives == 0 or negatives == 0:
        raise DatasetBuildError(
            f"训练失败：缺少正样本或负样本（positive={positives}, negative={negatives}）"
        )

    dataset = Dataset(
        X=X,
        y=y,
        feature_names=list(group_features),
        feature_group=group_key,
        total_received=total_received,
        dropped_null_label=dropped_null,
        sanitized_cells=sanitized,
    )

    logger.info(
        "dataset built: group=%s received=%d kept=%d positive=%d negative=%d "
        "dropped_null_label=%d sanitized_cells=%d features=%d",
        group_key, total_received, len(kept), positives, negatives, dropped_null,
        sanitized, len(dataset.feature_names),
    )
    return dataset
