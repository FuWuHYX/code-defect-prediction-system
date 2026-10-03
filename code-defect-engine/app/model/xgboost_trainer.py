"""XGBoost Baseline 训练器。

稳定基线优先，不做自动调参；所有随机过程统一 random_state（默认 42）。
基线超参数（保守、可解释）：
    n_estimators=200, max_depth=6, learning_rate=0.1,
    subsample=0.8, colsample_bytree=0.8
"""

from typing import List, Optional, Tuple

import numpy as np
from xgboost import XGBClassifier

from app.core.logger import get_logger
from app.schemas.model_schema import SPLIT_STRATIFIED_RANDOM, SPLIT_TIME_BASED

logger = get_logger(__name__)


class DataSplitError(Exception):
    """数据划分失败（单类别 / 未知方式），消息直接面向调用方。"""

BASELINE_PARAMS = {
    "n_estimators": 200,
    "max_depth": 6,
    "learning_rate": 0.1,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "eval_metric": "logloss",
}


def train_classifier(
    X_train: np.ndarray,
    y_train: np.ndarray,
    random_state: int = 42,
    **overrides,
) -> XGBClassifier:
    """训练 XGBClassifier 二分类基线模型。"""
    params = {**BASELINE_PARAMS, "random_state": random_state, **overrides}
    model = XGBClassifier(**params)
    model.fit(X_train, y_train)
    logger.info(
        "xgboost trained: train_samples=%d features=%d params=%s",
        X_train.shape[0], X_train.shape[1],
        {k: params[k] for k in ("n_estimators", "max_depth", "learning_rate")},
    )
    return model


def save_model(model: XGBClassifier, file_path) -> str:
    """保存模型 JSON 文件，返回实际路径字符串。"""
    path_str = str(file_path)
    model.save_model(path_str)
    logger.info("model saved: %s", path_str)
    return path_str


def load_model(file_path) -> Optional[XGBClassifier]:
    """加载已保存模型（本阶段仅备用，在线预测在后续阶段实现）。"""
    try:
        model = XGBClassifier()
        model.load_model(str(file_path))
        return model
    except Exception as e:  # noqa: BLE001
        logger.warning("model load failed: %s reason=%s", file_path, e)
        return None


def split_dataset(
    X: np.ndarray,
    y: np.ndarray,
    test_size: float,
    random_state: int = 42,
    method: str = "TIME_BASED",
    times: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, str]:
    """划分训练/测试集。

    TIME_BASED（正式实验默认）：
        按 commit_time 升序，较早 (1-test_size) 训练、较晚 test_size 测试，
        测试集时间全部晚于训练集，杜绝未来信息泄漏。
        commit_time 缺失/非法时直接抛 DataSplitError，绝不静默降级为随机划分。
    STRATIFIED_RANDOM：
        train_test_split + stratify=y（某类别样本数 < 2 时退化为普通划分）。

    returns: (X_train, X_test, y_train, y_test, actual_method)
    raises DataSplitError: TIME_BASED 缺 commit_time，或划分后某集只有单类别
        （两种情况都直接失败，不生成假指标）。
    """
    from sklearn.model_selection import train_test_split

    if method not in (SPLIT_TIME_BASED, SPLIT_STRATIFIED_RANDOM):
        raise DataSplitError(f"未知划分方式 {method}（可选 TIME_BASED/STRATIFIED_RANDOM）")

    if method == SPLIT_TIME_BASED and times is not None and np.all(np.isfinite(times)):
        order = np.argsort(times, kind="stable")  # 稳定排序：同刻 Commit 保持传入顺序
        n_test = max(1, int(round(len(y) * test_size)))
        n_test = min(n_test, len(y) - 1)
        test_idx = order[-n_test:]
        train_idx = order[:-n_test]
        X_train, X_test = X[train_idx], X[test_idx]
        y_train, y_test = y[train_idx], y[test_idx]
        _check_single_class(y_train, "训练集", actual_method=SPLIT_TIME_BASED)
        _check_single_class(y_test, "测试集", actual_method=SPLIT_TIME_BASED)
        return X_train, X_test, y_train, y_test, SPLIT_TIME_BASED

    if method == SPLIT_TIME_BASED:
        # 防泄漏硬约束：请求时间切分却拿不到有效 commit_time 时，绝不静默降级为
        # 随机划分（随机切分会破坏时间防泄漏假设、抬高指标），直接失败。
        raise DataSplitError(
            "TIME_BASED 划分缺少有效的 commit_time：拒绝降级为分层随机划分"
            "（随机切分会破坏时间防泄漏假设、抬高指标），请先补齐 commit_time"
        )

    stratify: Optional[np.ndarray] = y
    min_class_count = int(np.bincount(y).min())
    if min_class_count < 2:
        stratify = None
        logger.warning("stratify disabled: minority class has %d sample(s)", min_class_count)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=random_state, stratify=stratify
    )
    _check_single_class(y_train, "训练集", actual_method=SPLIT_STRATIFIED_RANDOM)
    _check_single_class(y_test, "测试集", actual_method=SPLIT_STRATIFIED_RANDOM)
    return X_train, X_test, y_train, y_test, SPLIT_STRATIFIED_RANDOM


def _check_single_class(y_split: np.ndarray, part_name: str, actual_method: str) -> None:
    """划分后单类别保护：直接报错，不生成假指标。"""
    classes = np.unique(y_split)
    if len(classes) < 2:
        raise DataSplitError(
            f"训练失败：{actual_method} 划分后{part_name}只有单类别"
            f"（classes={classes.tolist()}），无法可靠评估，请调整 test_size 或补充标注数据"
        )
