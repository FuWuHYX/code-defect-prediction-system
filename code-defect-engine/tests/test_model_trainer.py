"""数据集构建 + XGBoost Baseline 训练测试。

覆盖：
    1. 正常数据能够完成训练并保存模型文件
    2. label=None 的样本不会进入训练集
    3. 只有单一类别时正确报错
    4. NaN / Infinity 不导致崩溃（清洗后继续训练）
    5. 测试集单一类别时 ROC-AUC 返回 null 不崩溃
    6. 样本不足 / 缺少正负样本返回明确错误
    7. 重复训练生成新的模型版本文件
"""

import numpy as np
import pytest

from app.dataset.dataset_builder import DatasetBuildError, build_dataset
from app.model import xgboost_trainer
from app.model.model_evaluator import evaluate
from app.model.model_service import MODELS_DIR, ModelTrainError, train_model
from app.schemas.model_schema import (
    FEATURE_NAMES,
    EvaluationMetrics,
    ModelTrainRequest,
    TrainingSample,
)


def make_sample(label, seed=0, commit_id=None):
    """构造一条样本：缺陷样本特征整体偏大，正常样本偏小。"""
    rng = np.random.default_rng(seed)
    scale = 60.0 if label == 1 else 4.0
    values = {
        "la": abs(rng.normal(scale, 2)),
        "ld": abs(rng.normal(scale * 0.5, 1)),
        "lt": abs(rng.normal(300, 20)),
        "nf": int(abs(rng.normal(1 + scale / 20, 0.4))) + 1,
        "nd": 1,
        "ns": 1,
        "entropy": float(rng.random() * 2),
        "nuc": int(abs(rng.normal(scale, 3))),
        "age": float(abs(rng.normal(30, 5))),
        "ndev": int(abs(rng.normal(1 + scale / 30, 0.3))) + 1,
        "exp": float(int(abs(rng.normal(scale, 2)))),
        "rexp": float(int(abs(rng.normal(scale / 3, 1)))),
        "sexp": float(int(abs(rng.normal(scale / 2, 1)))),
        "complexity": float(int(abs(rng.normal(scale / 4, 1)))),
        "method_count": int(abs(rng.normal(scale / 5, 0.5))),
    }
    return TrainingSample(commit_id=commit_id, label=label, **values)


def make_dataset(n_normal=40, n_defect=20, offset=0):
    samples = [make_sample(0, seed=i + offset, commit_id=100 + i) for i in range(n_normal)]
    samples += [make_sample(1, seed=1000 + i + offset, commit_id=200 + i) for i in range(n_defect)]
    return samples


# ---------------------------------------------------------------
# 1. 数据集构建
# ---------------------------------------------------------------

def test_build_dataset_basic():
    dataset = build_dataset(make_dataset())
    assert dataset.X.shape == (60, len(FEATURE_NAMES))
    assert dataset.y.shape == (60,)
    assert set(np.unique(dataset.y)) == {0, 1}
    assert dataset.dropped_null_label == 0


def test_null_label_samples_are_dropped():
    """label=None（defect_label IS NULL）不进入训练集。"""
    samples = make_dataset(n_normal=10, n_defect=5)
    samples.append(TrainingSample(commit_id=999, label=None, la=1.0))
    dataset = build_dataset(samples)
    assert dataset.X.shape[0] == 15
    assert dataset.dropped_null_label == 1
    assert dataset.total_received == 16


def test_single_class_raises():
    """只有单一类别 → 明确报错。"""
    samples = [make_sample(0, seed=i) for i in range(10)]
    with pytest.raises(DatasetBuildError) as exc:
        build_dataset(samples)
    assert "缺少正样本或负样本" in str(exc.value)


def test_no_labeled_samples_raises():
    """完全没有有效标注样本 → 明确报错。"""
    with pytest.raises(DatasetBuildError) as exc:
        build_dataset([TrainingSample(commit_id=1, label=None)])
    assert "有效标注样本不足" in str(exc.value)


def test_nan_and_infinity_sanitized():
    """NaN / Infinity 被清洗为 0，不导致崩溃。"""
    samples = make_dataset(n_normal=10, n_defect=5)
    bad = samples[0]
    object.__setattr__(bad, "entropy", float("nan"))
    object.__setattr__(bad, "la", float("inf"))
    dataset = build_dataset(samples)
    assert dataset.sanitized_cells == 2
    assert np.isfinite(dataset.X).all()


# ---------------------------------------------------------------
# 2. 划分与训练
# ---------------------------------------------------------------

def test_split_stratified():
    samples = make_dataset()
    dataset = build_dataset(samples)
    X_train, X_test, y_train, y_test, actual = xgboost_trainer.split_dataset(
        dataset.X, dataset.y, test_size=0.2, random_state=42,
        method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM)
    assert X_train.shape[0] + X_test.shape[0] == 60
    assert actual == xgboost_trainer.SPLIT_STRATIFIED_RANDOM
    # 类别比例保持
    assert abs(y_train.mean() - dataset.y.mean()) < 0.05
    assert len(np.unique(y_test)) == 2


def test_time_based_split_missing_times_raises():
    """TIME_BASED 但缺 commit_time → 直接报错，绝不静默降级为随机划分。"""
    samples = make_dataset()
    dataset = build_dataset(samples)
    with pytest.raises(xgboost_trainer.DataSplitError) as exc:
        xgboost_trainer.split_dataset(dataset.X, dataset.y, test_size=0.2,
                                      method="TIME_BASED", times=None)
    assert "缺少有效的 commit_time" in str(exc.value)


def test_time_based_split_no_future_leakage():
    """TIME_BASED：测试集时间必须全部晚于训练集，杜绝未来信息泄漏。"""
    samples = make_dataset()
    dataset = build_dataset(samples)
    # 时间与标签交错（固定种子），保证按时间切分后训练/测试集都含两类
    times = np.random.default_rng(7).permutation(len(samples)).astype(float)

    X_train, X_test, y_train, y_test, actual = xgboost_trainer.split_dataset(
        dataset.X, dataset.y, test_size=0.2, random_state=42,
        method="TIME_BASED", times=times)
    assert actual == "TIME_BASED"
    assert X_train.shape[0] + X_test.shape[0] == 60
    assert len(np.unique(y_test)) == 2
    assert len(np.unique(y_train)) == 2


def test_time_based_split_single_class_raises():
    """TIME_BASED 测试集只有单类别 → 明确报错，不生成假指标。"""
    # 前 52 个样本两类混合，最后 13 个（时间最晚，进入测试集）全为负样本
    samples = ([make_sample(1, seed=100 + i) for i in range(30)]
               + [make_sample(0, seed=200 + i) for i in range(22)]
               + [make_sample(0, seed=300 + i) for i in range(13)])
    dataset = build_dataset(samples)
    times = np.arange(len(samples), dtype=float)
    with pytest.raises(xgboost_trainer.DataSplitError) as exc:
        xgboost_trainer.split_dataset(dataset.X, dataset.y, test_size=0.2,
                                      method="TIME_BASED", times=times)
    assert "测试集只有单类别" in str(exc.value)


def test_train_and_evaluate_and_save(tmp_path):
    """正常数据完整链路：训练 → 评估 → 保存。"""
    samples = make_dataset()
    dataset = build_dataset(samples)
    X_train, X_test, y_train, y_test, _ = xgboost_trainer.split_dataset(
        dataset.X, dataset.y, test_size=0.2, random_state=42,
        method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM)

    model = xgboost_trainer.train_classifier(X_train, y_train, random_state=42)
    metrics = evaluate(model, X_test, y_test)

    assert isinstance(metrics, EvaluationMetrics)
    assert metrics.accuracy is not None and metrics.accuracy > 0.5
    assert metrics.roc_auc is not None
    assert metrics.confusion_matrix is not None
    assert sum(sum(row) for row in metrics.confusion_matrix) == len(y_test)

    path = tmp_path / "xgboost-baseline_v1.json"
    saved = xgboost_trainer.save_model(model, path)
    assert saved == str(path)
    assert path.exists()
    # 重新加载可用
    loaded = xgboost_trainer.load_model(path)
    assert loaded is not None


def test_evaluate_single_class_test_set_no_crash():
    """测试集只有单一类别：ROC-AUC / PR-AUC 为 null，不崩溃。"""
    samples = make_dataset(n_normal=30, n_defect=30)
    dataset = build_dataset(samples)
    X_train, X_test, y_train, y_test, _ = xgboost_trainer.split_dataset(
        dataset.X, dataset.y, test_size=0.2, random_state=42,
        method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM)
    model = xgboost_trainer.train_classifier(X_train, y_train, random_state=42)

    # 强制构造单一类别测试集
    y_single = np.ones_like(y_test)
    metrics = evaluate(model, X_test, y_single)
    assert metrics.roc_auc is None
    assert metrics.pr_auc is None
    assert metrics.metric_note is not None
    assert metrics.accuracy is not None


# ---------------------------------------------------------------
# 3. 编排服务（model_service）
# ---------------------------------------------------------------

def test_train_model_end_to_end(tmp_path, monkeypatch):
    """编排服务完整链路 + 模型文件按版本保存。"""
    monkeypatch.setattr("app.model.model_service.MODELS_DIR", tmp_path)
    request = ModelTrainRequest(model_code="xgboost-baseline", model_version="v1",
                                split_method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM)
    result = train_model(request, make_dataset())

    assert result.train_samples + result.test_samples == 60
    assert result.positive_samples == 20
    assert result.negative_samples == 40
    assert result.metrics.f1 is not None
    assert result.model_file_path is not None
    assert (tmp_path / "xgboost-baseline_v1.json").exists()
    assert result.train_time_ms >= 0


def test_retrain_generates_new_version_file(tmp_path, monkeypatch):
    """重复训练生成新的模型版本文件，不覆盖旧版本。"""
    monkeypatch.setattr("app.model.model_service.MODELS_DIR", tmp_path)
    samples = make_dataset()

    train_model(ModelTrainRequest(model_code="xgboost-baseline", model_version="v1",
                                  split_method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM), samples)
    train_model(ModelTrainRequest(model_code="xgboost-baseline", model_version="v2",
                                  split_method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM), samples)

    assert (tmp_path / "xgboost-baseline_v1.json").exists()
    assert (tmp_path / "xgboost-baseline_v2.json").exists()


def test_train_model_rejects_single_class(tmp_path, monkeypatch):
    monkeypatch.setattr("app.model.model_service.MODELS_DIR", tmp_path)
    samples = [make_sample(0, seed=i) for i in range(12)]
    with pytest.raises(ModelTrainError) as exc:
        train_model(ModelTrainRequest(), samples)
    assert "缺少正样本或负样本" in str(exc.value)


# ---------------------------------------------------------------
# 4. 特征组实验（CODE / HISTORY / FUSION）
# ---------------------------------------------------------------

def test_feature_group_shapes():
    """三组特征列数正确：CODE=5、HISTORY=10、FUSION=15。"""
    samples = make_dataset()
    assert build_dataset(samples, "CODE").X.shape == (60, 5)
    assert build_dataset(samples, "HISTORY").X.shape == (60, 10)
    fusion = build_dataset(samples, "FUSION")
    assert fusion.X.shape == (60, 15)
    assert fusion.feature_names == FEATURE_NAMES
    with pytest.raises(DatasetBuildError):
        build_dataset(samples, "NOT_EXIST")


def test_three_groups_no_file_overwrite(tmp_path, monkeypatch):
    """同一版本下三个特征组模型文件互不覆盖。"""
    monkeypatch.setattr("app.model.model_service.MODELS_DIR", tmp_path)
    samples = make_dataset()
    for group, code in (("CODE", "xgboost-code"),
                        ("HISTORY", "xgboost-history"),
                        ("FUSION", "xgboost-fusion")):
        result = train_model(ModelTrainRequest(model_code=code, model_version="v1",
                                               feature_group=group,
                                               split_method=xgboost_trainer.SPLIT_STRATIFIED_RANDOM),
                             samples)
        assert result.feature_group == group
        assert len(result.feature_names) == {"CODE": 5, "HISTORY": 10, "FUSION": 15}[group]
    names = sorted(p.name for p in tmp_path.glob("*.json"))
    assert names == ["xgboost-code_v1.json", "xgboost-fusion_v1.json",
                     "xgboost-history_v1.json"]
