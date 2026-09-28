"""模型训练编排服务。

完整流程：
    接收 Spring Boot 传入的已标注样本
    → build_dataset（NULL 过滤 / NaN 清洗 / 类别校验）
    → split_dataset（stratify 优先）
    → train_classifier（XGBoost Baseline）
    → evaluate
    → save_model 到 models/ 目录
    → 返回 ModelTrainResult

模型文件命名：models/{model_code}_{model_version}.json
    model_version 由 Spring Boot 依据 model_info 现有版本递增后传入，
    重复训练自然生成新版本文件，不会覆盖旧实验产物。
"""

from pathlib import Path
from time import perf_counter

import numpy as np

from app.core.logger import get_logger
from app.dataset.dataset_builder import DatasetBuildError, build_dataset
from app.model import model_evaluator, xgboost_trainer
from app.model.xgboost_trainer import DataSplitError
from app.schemas.model_schema import (
    ModelTrainRequest,
    ModelTrainResult,
    TrainingSample,
)

logger = get_logger(__name__)

# 引擎根目录下 models/，例如 models/xgboost-baseline_v2.json
MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


class ModelTrainError(Exception):
    """训练失败（数据集不合法 / 训练异常），消息面向调用方。"""


def train_model(request: ModelTrainRequest,
                samples: list[TrainingSample]) -> ModelTrainResult:
    """执行一次完整训练并返回结果。

    raises ModelTrainError: 数据集不合法（样本不足 / 单一类别）、划分后单类别
        或训练过程异常。
    """
    started = perf_counter()
    logger.info(
        "model training started: model_code=%s model_version=%s feature_version=%s "
        "feature_group=%s split_method=%s test_size=%s random_state=%s received_samples=%d",
        request.model_code, request.model_version, request.feature_version,
        request.feature_group, request.split_method,
        request.test_size, request.random_state, len(samples),
    )

    # 1. 数据集构建（NULL 过滤 / NaN 清洗 / 类别校验 / 特征组切片）
    try:
        dataset = build_dataset(samples, feature_group=request.feature_group)
    except DatasetBuildError as e:
        raise ModelTrainError(str(e)) from e

    positive = int((dataset.y == 1).sum())
    negative = int((dataset.y == 0).sum())

    # 2. 划分训练/测试集（commit_time 仅用于 TIME_BASED 排序，不入特征）
    times = None
    if request.split_method == "TIME_BASED":
        times = np.array([s.commit_time if s.commit_time is not None else np.nan
                          for s in samples], dtype=np.float64)
        # 与 build_dataset 同序过滤：仅保留 label 有效的样本位置
        times = np.array([t for t, s in zip(times, samples) if s.label in (0, 1)],
                         dtype=np.float64)
    try:
        X_train, X_test, y_train, y_test, actual_method = xgboost_trainer.split_dataset(
            dataset.X, dataset.y,
            test_size=request.test_size,
            random_state=request.random_state,
            method=request.split_method,
            times=times,
        )
    except DataSplitError as e:
        raise ModelTrainError(str(e)) from e

    # 3. 训练（scale_pos_weight 按训练集正负比加权，缓解缺陷数据类别不平衡）
    pos_in_train = int((y_train == 1).sum())
    neg_in_train = int((y_train == 0).sum())
    scale_pos_weight = round(neg_in_train / pos_in_train, 4) if pos_in_train else 1.0
    model = xgboost_trainer.train_classifier(
        X_train, y_train, random_state=request.random_state,
        scale_pos_weight=scale_pos_weight,
    )

    # 4. 评估
    metrics = model_evaluator.evaluate(model, X_test, y_test)

    # 5. 保存模型文件（模型代码含特征组，版本化文件名，互不覆盖）
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    file_path = MODELS_DIR / f"{request.model_code}_{request.model_version}.json"
    saved_path = xgboost_trainer.save_model(model, file_path)

    elapsed_ms = int((perf_counter() - started) * 1000)
    logger.info(
        "model training finished: group=%s split=%s train=%d test=%d positive=%d negative=%d "
        "scale_pos_weight=%s sanitized_cells=%d elapsed_ms=%d file=%s",
        dataset.feature_group, actual_method, X_train.shape[0], X_test.shape[0],
        positive, negative, scale_pos_weight, dataset.sanitized_cells, elapsed_ms, saved_path,
    )

    return ModelTrainResult(
        model_code=request.model_code,
        feature_version=request.feature_version,
        model_version=request.model_version,
        framework="XGBoost",
        feature_group=dataset.feature_group,
        split_method=actual_method,
        total_samples=dataset.total_received,
        train_samples=int(X_train.shape[0]),
        test_samples=int(X_test.shape[0]),
        positive_samples=positive,
        negative_samples=negative,
        metrics=metrics,
        model_file_path=saved_path,
        feature_names=dataset.feature_names,
        train_time_ms=elapsed_ms,
    )
