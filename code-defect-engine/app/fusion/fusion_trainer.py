"""Final Fusion 两模型训练：783 维（15 JIT + 768 CodeBERT CLS）。

公平性 / 防泄漏：
    - 直接消费 data/fusion/fusion_dataset.npz 与 final_experiment_split.json，
      不重新划分；两个模型同一 train/val/test；
    - LR 的 StandardScaler 与 LogisticRegression 组成 sklearn Pipeline，
      只在 train 段 fit；val/test 不参与任何参数学习；
    - XGBoost 复用 app.model.xgboost_trainer 的固定超参与训练风格，
      scale_pos_weight 只按 train 段正负比计算；不做自动调参；
    - 版本号 = max(文件, model_info) + 1，目标文件已存在即拒绝覆盖。

产物：
    models/final-fusion-lr_vN.joblib(+ .meta.json)
    models/final-fusion-xgboost_vN.json(+ .meta.json)
    results/final_fusion_experiment.json
    model_info 新增两行（model_type=FUSION，不改表结构）
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Callable, Optional

# Web 化训练的阶段进度回调：cb(stage, percent, message)；默认 None 时脚本行为不变
ProgressCallback = Callable[[str, int, str], None]

from app.core.logger import get_logger
from app.feature.feature_utils import DEFAULT_FEATURE_VERSION
from app.finetune.metrics import compute_classification_metrics
from app.fusion.fusion_config import (
    DEFECT_DECISION_THRESHOLD,
    EMBEDDING_DIM,
    FEATURE_LAYOUT,
    FINAL_FUSION_EXPERIMENT_JSON,
    FINAL_FUSION_LR_CODE,
    FINAL_FUSION_LR_FRAMEWORK,
    FINAL_FUSION_LR_NAME,
    FINAL_FUSION_LR_STEM,
    FINAL_FUSION_XGB_CODE,
    FINAL_FUSION_XGB_FRAMEWORK,
    FINAL_FUSION_XGB_NAME,
    FINAL_FUSION_XGB_STEM,
    FINAL_SPLIT_JSON,
    FUSION_DIM,
    FUSION_MODEL_TYPE,
    FUSION_NPZ,
    JIT_DIM,
    LR_CLASS_WEIGHT,
    LR_MAX_ITER,
    LR_PENALTY,
    LR_SOLVER,
    MODELS_DIR,
    RANDOM_SEED,
    SPLIT_STRATEGY,
)
from app.fusion.fusion_data import FusionArrays, load_fusion_arrays
from app.model import model_evaluator, xgboost_trainer
from app.retrain.comparison import normalize_metrics
from app.schemas.model_schema import FEATURE_NAMES

logger = get_logger(__name__)


class FusionTrainError(RuntimeError):
    """Final Fusion 训练失败（单类别 / 版本冲突 / 维度异常等）。"""


@dataclass
class FusionTrainRecord:
    model_name: str
    model_code: str
    model_type: str
    framework: str
    version: str
    metrics: dict                 # test，CM 已归一为 [[TN,FP],[FN,TP]]
    val_metrics: dict
    model_path: str
    meta_path: str
    params: dict
    train_samples: int
    val_samples: int
    test_samples: int
    train_time_ms: int
    model_info_id: Optional[int] = None


# ---------------------------------------------------------------
# 版本管理（文件 + model_info 双口径，绝不覆盖）
# ---------------------------------------------------------------

def next_fusion_version(
    stem: str,
    ext: str,
    model_code: str,
    models_dir: Path = MODELS_DIR,
    conn=None,
) -> int:
    pattern = re.compile(rf"{re.escape(stem)}_v(\d+)\.{re.escape(ext)}$",
                         re.IGNORECASE)
    max_v = 0
    models_dir = Path(models_dir)
    if models_dir.exists():
        for f in models_dir.iterdir():
            m = pattern.search(f.name)
            if m:
                max_v = max(max_v, int(m.group(1)))
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT model_version FROM model_info WHERE model_code = %s",
                (model_code,),
            )
            for row in cur.fetchall():
                m = re.fullmatch(r"v(\d+)", str(row["model_version"]))
                if m:
                    max_v = max(max_v, int(m.group(1)))
    return max_v + 1


def register_fusion_model_info(
    conn,
    *,
    model_name: str,
    model_code: str,
    framework: str,
    version: str,
    file_path: Path,
    train_samples: int,
    metrics: dict,
    description: str,
) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO model_info
              (model_name, model_code, model_type, model_version, framework,
               file_path, train_dataset, train_samples, train_time,
               precision_score, recall_score, f1_score, roc_auc, pr_auc,
               is_default, status, description, create_time, update_time)
            VALUES
              (%s, %s, %s, %s, %s,
               %s, %s, %s, %s,
               %s, %s, %s, %s, %s,
               0, 1, %s, NOW(), NOW())
            """,
            (
                model_name, model_code, FUSION_MODEL_TYPE, version, framework,
                str(file_path),
                "data/fusion/fusion_dataset.npz + results/final_experiment_split.json",
                train_samples,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                metrics["precision"], metrics["recall"], metrics["f1"],
                metrics["roc_auc"], metrics["pr_auc"],
                description,
            ),
        )
        conn.commit()
        return cur.lastrowid


# ---------------------------------------------------------------
# 公共校验
# ---------------------------------------------------------------

def _assert_binary(y, part: str) -> None:
    classes = sorted(set(int(v) for v in y))
    if classes != [0, 1]:
        raise FusionTrainError(
            f"{part} 段类别为 {classes}，必须同时包含 0/1，拒绝训练/评估"
        )


def _sklearn_metrics(pipeline_or_model, X, y) -> dict:
    probs = pipeline_or_model.predict_proba(X)[:, 1]
    preds = (probs >= DEFECT_DECISION_THRESHOLD).astype(int)
    return normalize_metrics(
        compute_classification_metrics(y, preds, probs)
    )


# ---------------------------------------------------------------
# A. Final Fusion-LR
# ---------------------------------------------------------------

def make_lr_pipeline(seed: int = RANDOM_SEED):
    """StandardScaler（Pipeline 内只 fit train）+ 固定超参 LR。"""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    return Pipeline([
        ("scaler", StandardScaler()),
        ("logreg", LogisticRegression(
            max_iter=LR_MAX_ITER,
            class_weight=LR_CLASS_WEIGHT,
            random_state=seed,
        )),
    ])


def _emit(cb: Optional[ProgressCallback], stage: str, percent: int,
          message: str) -> None:
    if cb is not None:
        cb(stage, percent, message)


def train_fusion_lr(
    arrays: FusionArrays,
    *,
    conn=None,
    models_dir: Path = MODELS_DIR,
    persist: bool = True,
    register_db: bool = True,
    seed: int = RANDOM_SEED,
    progress_cb: Optional[ProgressCallback] = None,
) -> FusionTrainRecord:
    started = perf_counter()
    X_train, y_train = arrays.xy("train")
    X_val, y_val = arrays.xy("val")
    X_test, y_test = arrays.xy("test")
    _assert_binary(y_train, "train")
    _assert_binary(y_test, "test")

    _emit(progress_cb, "training_lr", 25,
          "训练 Final Fusion-LR（StandardScaler + LogisticRegression，仅 fit train）")
    pipeline = make_lr_pipeline(seed=seed)
    pipeline.fit(X_train, y_train)  # scaler 与 LR 均只在 train 学习
    _emit(progress_cb, "evaluating_lr", 35, "评估 Final Fusion-LR（val / test）")
    test_metrics = _sklearn_metrics(pipeline, X_test, y_test)
    val_metrics = _sklearn_metrics(pipeline, X_val, y_val)

    _emit(progress_cb, "registering_lr", 42,
          "保存 LR 模型文件并注册 model_info")

    params = {
        "scaler": "StandardScaler(fit=train_only)",
        "logistic_regression": {
            "max_iter": LR_MAX_ITER,
            "class_weight": LR_CLASS_WEIGHT,
            "random_state": seed,
            "solver": LR_SOLVER,
            "penalty": LR_PENALTY,
        },
        "decision_threshold": DEFECT_DECISION_THRESHOLD,
    }
    record = _persist_record(
        kind="lr", conn=conn, models_dir=models_dir,
        persist=persist, register_db=register_db, seed=seed,
        model=dict(pipeline=pipeline),
        arrays=arrays, metrics=test_metrics, val_metrics=val_metrics,
        params=params, started=started,
    )
    logger.info(
        "final fusion LR %s: test f1=%.4f roc=%s pr=%s",
        record.version, test_metrics["f1"],
        test_metrics["roc_auc"], test_metrics["pr_auc"],
    )
    return record


# ---------------------------------------------------------------
# B. Final Fusion-XGBoost
# ---------------------------------------------------------------

def train_fusion_xgb(
    arrays: FusionArrays,
    *,
    conn=None,
    models_dir: Path = MODELS_DIR,
    persist: bool = True,
    register_db: bool = True,
    seed: int = RANDOM_SEED,
    progress_cb: Optional[ProgressCallback] = None,
) -> FusionTrainRecord:
    started = perf_counter()
    X_train, y_train = arrays.xy("train")
    X_val, y_val = arrays.xy("val")
    X_test, y_test = arrays.xy("test")
    _assert_binary(y_train, "train")
    _assert_binary(y_test, "test")

    pos = int((y_train == 1).sum())
    neg = int((y_train == 0).sum())
    scale_pos_weight = round(neg / pos, 4)
    _emit(progress_cb, "training_xgb", 55,
          f"训练 Final Fusion-XGBoost（固定超参，scale_pos_weight={scale_pos_weight}）")
    model = xgboost_trainer.train_classifier(
        X_train, y_train, random_state=seed, scale_pos_weight=scale_pos_weight
    )
    # 与 XGB baseline 完全相同的评估口径
    _emit(progress_cb, "evaluating_xgb", 72, "评估 Final Fusion-XGBoost（val / test）")
    test_metrics = normalize_metrics(
        model_evaluator.evaluate(model, X_test, y_test).model_dump(mode="json")
    )
    val_metrics = normalize_metrics(
        model_evaluator.evaluate(model, X_val, y_val).model_dump(mode="json")
    )

    _emit(progress_cb, "registering_xgb", 82,
          "保存 XGBoost 模型文件并注册 model_info")

    params = {
        "xgboost": {
            **xgboost_trainer.BASELINE_PARAMS,
            "random_state": seed,
            "scale_pos_weight": scale_pos_weight,
        },
        "note": "复用 XGBoost baseline 固定超参，不做自动调参；val 不参与训练",
    }
    record = _persist_record(
        kind="xgboost", conn=conn, models_dir=models_dir,
        persist=persist, register_db=register_db, seed=seed,
        model=dict(xgb=model),
        arrays=arrays, metrics=test_metrics, val_metrics=val_metrics,
        params=params, started=started,
    )
    logger.info(
        "final fusion XGBoost %s: test f1=%.4f roc=%s pr=%s spw=%s",
        record.version, test_metrics["f1"], test_metrics["roc_auc"],
        test_metrics["pr_auc"], scale_pos_weight,
    )
    return record


# ---------------------------------------------------------------
# 持久化（joblib / XGB JSON + meta sidecar + model_info）
# ---------------------------------------------------------------

def _persist_record(
    *,
    kind: str,
    conn,
    models_dir: Path,
    persist: bool,
    register_db: bool,
    seed: int,
    model: dict,
    arrays: FusionArrays,
    metrics: dict,
    val_metrics: dict,
    params: dict,
    started: float,
) -> FusionTrainRecord:
    if kind == "lr":
        stem, ext, code, name, framework = (
            FINAL_FUSION_LR_STEM, "joblib", FINAL_FUSION_LR_CODE,
            FINAL_FUSION_LR_NAME, FINAL_FUSION_LR_FRAMEWORK,
        )
    elif kind == "xgboost":
        stem, ext, code, name, framework = (
            FINAL_FUSION_XGB_STEM, "json", FINAL_FUSION_XGB_CODE,
            FINAL_FUSION_XGB_NAME, FINAL_FUSION_XGB_FRAMEWORK,
        )
    else:  # pragma: no cover - 防御性分支
        raise FusionTrainError(f"未知 fusion 模型类型：{kind}")

    n_train = len(arrays.ids_by_split["train"])
    n_val = len(arrays.ids_by_split["val"])
    n_test = len(arrays.ids_by_split["test"])

    models_dir = Path(models_dir)
    version_conn = conn if (persist and register_db) else None
    version_int = next_fusion_version(
        stem, ext, code, models_dir, version_conn
    )
    version = f"v{version_int}"
    file_path = models_dir / f"{stem}_{version}.{ext}"
    meta_path = models_dir / f"{stem}_{version}.meta.json"
    elapsed_ms = int((perf_counter() - started) * 1000)

    meta = {
        "model_name": name,
        "model_code": code,
        "model_type": FUSION_MODEL_TYPE,
        "version": version,
        "framework": framework,
        "feature_layout": FEATURE_LAYOUT,
        # 训练所用的特征版本：在线推理必须按它去 feature_data 取数（口径闭环）
        "feature_version": DEFAULT_FEATURE_VERSION,
        "dimensions": {
            "jit_dim": JIT_DIM,
            "embedding_dim": EMBEDDING_DIM,
            "fusion_dim": FUSION_DIM,
            "jit_feature_names": list(FEATURE_NAMES),
        },
        "split_strategy": SPLIT_STRATEGY,
        "random_seed": seed,
        "train_samples": n_train,
        "val_samples": n_val,
        "test_samples": n_test,
        "params": params,
        "metrics": {"test": metrics, "val": val_metrics},
        "created_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    model_info_id = None
    if persist:
        if file_path.exists():
            raise FusionTrainError(f"模型文件已存在，拒绝覆盖：{file_path}")
        models_dir.mkdir(parents=True, exist_ok=True)
        if kind == "lr":
            import joblib

            joblib.dump(model["pipeline"], file_path)
        else:
            xgboost_trainer.save_model(model["xgb"], file_path)
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)
        logger.info("fusion model saved: %s", file_path)

        if register_db and conn is not None:
            desc = (
                f"{name} {FEATURE_LAYOUT}={FUSION_DIM}维; "
                f"{SPLIT_STRATEGY} seed={seed}; test_f1={metrics['f1']:.4f}; "
                f"roc_auc={metrics['roc_auc']:.4f}"
            )
            model_info_id = register_fusion_model_info(
                conn, model_name=name, model_code=code, framework=framework,
                version=version, file_path=file_path, train_samples=n_train,
                metrics=metrics, description=desc,
            )

    return FusionTrainRecord(
        model_name=name, model_code=code, model_type=FUSION_MODEL_TYPE,
        framework=framework, version=version, metrics=metrics,
        val_metrics=val_metrics, model_path=str(file_path),
        meta_path=str(meta_path), params=params,
        train_samples=n_train, val_samples=n_val, test_samples=n_test,
        train_time_ms=elapsed_ms, model_info_id=model_info_id,
    )


# ---------------------------------------------------------------
# 编排：两个模型 + 实验明细
# ---------------------------------------------------------------

def run_final_fusion(
    *,
    conn=None,
    npz_path=FUSION_NPZ,
    split_json=FINAL_SPLIT_JSON,
    models_dir: Path = MODELS_DIR,
    persist: bool = True,
    register_db: bool = True,
    seed: int = RANDOM_SEED,
    experiment_json: Path = FINAL_FUSION_EXPERIMENT_JSON,
    progress_cb: Optional[ProgressCallback] = None,
) -> dict:
    """加载校验数据 → 训练 LR/XGB → 写 results/final_fusion_experiment.json。

    progress_cb 非空时按阶段回调（validating / loading_embeddings /
    training_lr / evaluating_lr / registering_lr / training_xgb /
    evaluating_xgb / registering_xgb / finalizing），供 Web 训练任务轮询。
    """
    started = perf_counter()
    _emit(progress_cb, "validating", 5, "校验 fusion_dataset.npz 与固化 split")
    arrays = load_fusion_arrays(npz_path, split_json)
    stats = arrays.stats()
    for part in ("train", "test"):
        _assert_binary(
            arrays.labels[getattr(arrays, f"{part}_idx")], part
        )

    _emit(progress_cb, "loading_embeddings", 12,
          "加载 783 维数据集（CodeBERT CLS 取 npz 缓存，重训无需重新编码）")
    lr_rec = train_fusion_lr(
        arrays, conn=conn, models_dir=models_dir,
        persist=persist, register_db=register_db, seed=seed,
        progress_cb=progress_cb,
    )
    xgb_rec = train_fusion_xgb(
        arrays, conn=conn, models_dir=models_dir,
        persist=persist, register_db=register_db, seed=seed,
        progress_cb=progress_cb,
    )

    def _rec_payload(r: FusionTrainRecord) -> dict:
        return {
            "model_name": r.model_name,
            "model_code": r.model_code,
            "model_type": r.model_type,
            "model_version": r.version,
            "framework": r.framework,
            "train_samples": r.train_samples,
            "val_samples": r.val_samples,
            "test_samples": r.test_samples,
            "val_used_for_training": False,
            "params": r.params,
            "metrics": r.metrics,
            "val_metrics": r.val_metrics,
            "model_path": r.model_path,
            "meta_path": r.meta_path,
            "model_info_id": r.model_info_id,
            "train_time_ms": r.train_time_ms,
        }

    payload = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_source": {
            "npz": str(npz_path).replace("\\", "/"),
            "split": str(split_json).replace("\\", "/"),
            "note": "禁止重新划分；两模型使用同一 train/val/test",
        },
        "sample_statistics": stats,
        "split": {
            "strategy": SPLIT_STRATEGY,
            "random_seed": seed,
            "train_commit_ids": arrays.ids_by_split["train"],
            "val_commit_ids": arrays.ids_by_split["val"],
            "test_commit_ids": arrays.ids_by_split["test"],
        },
        "feature_dimensions": {
            "jit_dim": JIT_DIM,
            "codebert_embedding_dim": EMBEDDING_DIM,
            "fusion_dim": FUSION_DIM,
            "fusion_dim_is_783": FUSION_DIM == 783,
            "feature_layout": FEATURE_LAYOUT,
            "feature_version": DEFAULT_FEATURE_VERSION,
        },
        "models": {
            "fusion_lr": _rec_payload(lr_rec),
            "fusion_xgboost": _rec_payload(xgb_rec),
        },
        "runtime_seconds": round(perf_counter() - started, 3),
    }

    if persist:
        _emit(progress_cb, "finalizing", 92,
              "写入 final_fusion_experiment.json 实验明细")
        experiment_json = Path(experiment_json)
        experiment_json.parent.mkdir(parents=True, exist_ok=True)
        with open(experiment_json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        logger.info("final fusion experiment written: %s", experiment_json)

    return {"lr": lr_rec, "xgb": xgb_rec, "experiment": payload}
