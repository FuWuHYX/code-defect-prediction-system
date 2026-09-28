"""增量训练执行器：XGBoost / SGDClassifier 两条增量链路 + 类别防灾 + 版本管理。

XGBoost 增量（--incremental 语义）：
    - XGBClassifier.fit(X_mix, y_mix, xgb_model=<旧模型文件>)：
      只在旧模型基础上【新增树】，旧树不被重新优化；
    - 新模型保存为 models/{stem}_v{N}_incremental.json（绝不覆盖旧模型）。

SGD 增量（SEMANTIC_SGD / FUSION_SGD，不替换既有 LogisticRegression）：
    - 从旧 Pipeline(joblib) 提取已 fit 的 StandardScaler；
    - SGDClassifier(loss="log_loss") 对缩放后的混合集做多轮 partial_fit；
    - 新模型保存为 Pipeline(scaler, sgd) → models/{stem}_v{N}_incremental.joblib。

类别防灾（规格十八）：
    - 输出 new_positive / new_negative / positive_ratio；
    - 极度失衡（正类占比越界）打印警告；
    - 混合训练集单一类别 → 直接拒绝训练。
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.core.logger import get_logger
from app.model import xgboost_trainer
from app.model.xgboost_trainer import BASELINE_PARAMS

logger = get_logger(__name__)

# 正类占比越界阈值（超出即告警；是否继续由调用方结合 replay 决定）
IMBALANCE_WARN_RATIO = 0.9


class IncrementalTrainError(RuntimeError):
    """增量训练失败（单类别 / 版本冲突 / base 模型非法等）。"""


# ---------------------------------------------------------------
# 类别防灾
# ---------------------------------------------------------------

@dataclass
class ClassBalanceStats:
    new_positive: int
    new_negative: int
    mixed_positive: int
    mixed_negative: int
    replay_positive: int
    replay_negative: int

    @property
    def new_positive_ratio(self) -> float:
        total = self.new_positive + self.new_negative
        return round(self.new_positive / total, 4) if total else 0.0

    @property
    def mixed_positive_ratio(self) -> float:
        total = self.mixed_positive + self.mixed_negative
        return round(self.mixed_positive / total, 4) if total else 0.0

    def as_dict(self) -> dict:
        return {
            "new_positive": self.new_positive,
            "new_negative": self.new_negative,
            "new_positive_ratio": self.new_positive_ratio,
            "replay_positive": self.replay_positive,
            "replay_negative": self.replay_negative,
            "mixed_positive": self.mixed_positive,
            "mixed_negative": self.mixed_negative,
            "mixed_positive_ratio": self.mixed_positive_ratio,
        }


def check_incremental_balance(
    y_new: np.ndarray,
    y_replay: Optional[np.ndarray] = None,
) -> ClassBalanceStats:
    """输出类别统计；混合集单类别直接拒绝训练，极度失衡警告。"""
    y_new = np.asarray(y_new).astype(int)
    new_pos = int((y_new == 1).sum())
    new_neg = int((y_new == 0).sum())
    rep_pos = rep_neg = 0
    if y_replay is not None and len(y_replay):
        y_replay = np.asarray(y_replay).astype(int)
        rep_pos = int((y_replay == 1).sum())
        rep_neg = int((y_replay == 0).sum())

    stats = ClassBalanceStats(
        new_positive=new_pos, new_negative=new_neg,
        mixed_positive=new_pos + rep_pos, mixed_negative=new_neg + rep_neg,
        replay_positive=rep_pos, replay_negative=rep_neg,
    )
    logger.info("incremental class stats: %s", stats.as_dict())

    if stats.mixed_positive == 0 or stats.mixed_negative == 0:
        raise IncrementalTrainError(
            "增量训练集（含 replay 后）只有单一类别，拒绝训练："
            f"positive={stats.mixed_positive} negative={stats.mixed_negative}"
        )
    if new_pos == 0 or new_neg == 0:
        logger.warning(
            "新增样本单一类别（pos=%d neg=%d），仅靠回放维持两类；"
            "建议尽快补充另一类标注",
            new_pos, new_neg,
        )
    ratio = stats.mixed_positive_ratio
    if ratio >= IMBALANCE_WARN_RATIO or ratio <= 1 - IMBALANCE_WARN_RATIO:
        logger.warning(
            "混合训练集类别极度失衡：positive_ratio=%.4f（阈值 %.2f）",
            ratio, IMBALANCE_WARN_RATIO,
        )
    return stats


# ---------------------------------------------------------------
# 版本管理（文件 + model_info 双口径；v{N} 与 v{N}_incremental 都计入）
# ---------------------------------------------------------------

def next_incremental_version(
    stem: str,
    ext: str,
    models_dir: Path,
    model_code: str,
    conn=None,
) -> int:
    """取 max(现有文件版本, model_info 版本) + 1；增量文件名同样计入。"""
    pattern = re.compile(
        rf"{re.escape(stem)}_v(\d+)(?:_incremental)?\.{re.escape(ext)}$",
        re.IGNORECASE,
    )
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
                m = re.fullmatch(r"v(\d+)(?:_incremental)?", str(row["model_version"]))
                if m:
                    max_v = max(max_v, int(m.group(1)))
    return max_v + 1


def register_incremental_model_info(
    conn,
    *,
    model_name: str,
    model_code: str,
    model_type: str,
    version: str,
    framework: str,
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
                model_name, model_code, model_type, version, framework,
                str(file_path), "incremental (base + delta, see meta sidecar)",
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
# XGBoost 增量
# ---------------------------------------------------------------

def increment_xgboost(
    base_model_path: Path,
    X_mix: np.ndarray,
    y_mix: np.ndarray,
    *,
    seed: int = 42,
    scale_pos_weight: Optional[float] = None,
) -> Tuple[object, float, dict]:
    """在旧模型基础上新增树（xgb_model=旧文件），返回 (model, spw, params)。"""
    base_model_path = Path(base_model_path)
    if not base_model_path.exists():
        raise IncrementalTrainError(f"base 模型不存在：{base_model_path}")

    y_mix = np.asarray(y_mix).astype(int)
    pos, neg = int((y_mix == 1).sum()), int((y_mix == 0).sum())
    if pos == 0 or neg == 0:
        raise IncrementalTrainError(
            f"增量训练集单一类别（pos={pos} neg={neg}），拒绝训练"
        )
    spw = float(scale_pos_weight) if scale_pos_weight else round(neg / pos, 4)
    params = {**BASELINE_PARAMS, "random_state": seed, "scale_pos_weight": spw}

    import xgboost as xgb

    model = xgb.XGBClassifier(**params)
    # xgb_model=旧文件路径：旧树全部保留，本次 fit 只新增 BASELINE_PARAMS
    # 中 n_estimators 棵新树（不重新优化旧树）
    model.fit(X_mix, y_mix, xgb_model=str(base_model_path))
    logger.info(
        "xgboost incremental fit done: base=%s new_trees=%d mixed=%d spw=%.4f",
        base_model_path.name, params["n_estimators"], len(y_mix), spw,
    )
    return model, spw, params


def save_xgb_incremental(
    model,
    *,
    stem: str,
    models_dir: Path,
    base_model_code: str,
    base_version_label: str,
    base_model_path: Path,
    base_dataset_version: str,
    new_dataset_version: str,
    incremental_samples: int,
    replay_samples: int,
    replay_ratio: float,
    scale_pos_weight: float,
    params: dict,
    conn=None,
) -> Tuple[Path, dict]:
    """保存增量模型为新版本 {stem}_v{N}_incremental.json + meta sidecar。"""
    models_dir = Path(models_dir)
    # 增量版本号基于【base 模型的 model_code】序列，与全量训练共用一根
    next_v = next_incremental_version(stem, "json", models_dir, base_model_code, conn)
    file_path = models_dir / f"{stem}_v{next_v}_incremental.json"
    if file_path.exists():
        raise IncrementalTrainError(f"模型文件已存在，拒绝覆盖：{file_path}")
    models_dir.mkdir(parents=True, exist_ok=True)
    xgboost_trainer.save_model(model, file_path)

    meta = {
        "model_code": base_model_code,
        "model_version": f"v{next_v}_incremental",
        "base_model": str(base_model_path),
        "base_version": base_version_label,
        "base_dataset": base_dataset_version,
        "dataset_version": new_dataset_version,
        "incremental_samples": int(incremental_samples),
        "replay_samples": int(replay_samples),
        "replay_ratio": replay_ratio,
        "scale_pos_weight": scale_pos_weight,
        "params": params,
        "created_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(models_dir / f"{stem}_v{next_v}_incremental.meta.json", "w",
              encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    logger.info("incremental xgboost saved: %s (v%d_incremental)", file_path, next_v)
    return file_path, meta


def register_xgb_incremental(
    conn, *, display_name: str, model_code: str, version: str,
    file_path: Path, train_samples: int, metrics: dict, description: str,
) -> int:
    return register_incremental_model_info(
        conn, model_name=display_name, model_code=model_code,
        model_type="BASELINE", version=version, framework="XGBoost",
        file_path=file_path, train_samples=train_samples,
        metrics=metrics, description=description,
    )


# ---------------------------------------------------------------
# SGD 增量（SEMANTIC_SGD / FUSION_SGD）
# ---------------------------------------------------------------

def load_base_pipeline(base_model_path: Path):
    """加载旧 joblib Pipeline 并提取已 fit 的 StandardScaler。"""
    import joblib

    base_model_path = Path(base_model_path)
    if not base_model_path.exists():
        raise IncrementalTrainError(f"base 模型不存在：{base_model_path}")
    pipeline = joblib.load(base_model_path)
    if not hasattr(pipeline, "named_steps") or "scaler" not in pipeline.named_steps:
        raise IncrementalTrainError(
            f"base 模型不是预期的 Pipeline(scaler, classifier)：{base_model_path}"
        )
    return pipeline


def increment_sgd(
    base_scaler,
    X_mix_raw: np.ndarray,
    y_mix: np.ndarray,
    *,
    seed: int = 42,
    epochs: int = 3,
    class_weight: str = "balanced",
) -> object:
    """SGDClassifier(loss="log_loss") 多轮 partial_fit 增量训练。

    X_mix_raw 必须用【旧 scaler】transform（scaler 不再重新 fit，
    保证新旧特征空间一致）。
    class_weight="balanced" 会被换算为显式权重 dict —— sklearn 不允许
    partial_fit 搭配字符串 "balanced"。
    """
    from sklearn.linear_model import SGDClassifier
    from sklearn.utils.class_weight import compute_class_weight

    if epochs < 1:
        raise IncrementalTrainError("epochs 至少为 1（partial_fit 轮数）")
    y_mix = np.asarray(y_mix).astype(int)
    pos, neg = int((y_mix == 1).sum()), int((y_mix == 0).sum())
    if pos == 0 or neg == 0:
        raise IncrementalTrainError(
            f"增量训练集单一类别（pos={pos} neg={neg}），拒绝训练"
        )
    X_scaled = base_scaler.transform(X_mix_raw)

    if isinstance(class_weight, str) and class_weight == "balanced":
        weights = compute_class_weight(
            "balanced", classes=np.array([0, 1]), y=y_mix
        )
        class_weight = {0: float(weights[0]), 1: float(weights[1])}

    sgd = SGDClassifier(
        loss="log_loss", random_state=seed, class_weight=class_weight,
    )
    rng = np.random.default_rng(seed)
    for epoch in range(1, epochs + 1):
        order = rng.permutation(len(y_mix))
        sgd.partial_fit(X_scaled[order], y_mix[order], classes=np.array([0, 1]))
        logger.info(
            "sgd partial_fit epoch=%d/%d samples=%d",
            epoch, epochs, len(y_mix),
        )
    return sgd


def save_sgd_incremental(
    scaler,
    sgd,
    *,
    stem: str,
    models_dir: Path,
    model_code: str,
    model_name: str,
    base_model_path: Path,
    base_dataset_version: str,
    new_dataset_version: str,
    incremental_samples: int,
    replay_samples: int,
    replay_ratio: float,
    epochs: int,
    seed: int,
    conn=None,
) -> Tuple[Path, dict]:
    """保存 Pipeline(scaler, sgd) 为 {stem}_v{N}_incremental.joblib + meta。"""
    import joblib
    from sklearn.pipeline import Pipeline

    models_dir = Path(models_dir)
    next_v = next_incremental_version(stem, "joblib", models_dir, model_code, conn)
    file_path = models_dir / f"{stem}_v{next_v}_incremental.joblib"
    if file_path.exists():
        raise IncrementalTrainError(f"模型文件已存在，拒绝覆盖：{file_path}")
    models_dir.mkdir(parents=True, exist_ok=True)
    pipeline = Pipeline([("scaler", scaler), ("classifier", sgd)])
    joblib.dump(pipeline, file_path)

    meta = {
        "model_code": model_code,
        "model_name": model_name,
        "model_version": f"v{next_v}_incremental",
        "model_kind": "SGD_INCREMENTAL",
        "sgd_loss": "log_loss",
        "base_model": str(base_model_path),
        "base_dataset": base_dataset_version,
        "dataset_version": new_dataset_version,
        "incremental_samples": int(incremental_samples),
        "replay_samples": int(replay_samples),
        "replay_ratio": replay_ratio,
        "partial_fit_epochs": epochs,
        "random_seed": seed,
        "created_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(models_dir / f"{stem}_v{next_v}_incremental.meta.json", "w",
              encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    logger.info("incremental sgd saved: %s (v%d_incremental)", file_path, next_v)
    return file_path, meta


def register_sgd_incremental(
    conn, *, model_name: str, model_code: str, version: str,
    file_path: Path, train_samples: int, metrics: dict, description: str,
) -> int:
    return register_incremental_model_info(
        conn, model_name=model_name, model_code=model_code,
        model_type="SEMANTIC", version=version,
        framework="Transformers + scikit-learn (SGD)",
        file_path=file_path, train_samples=train_samples,
        metrics=metrics, description=description,
    )
