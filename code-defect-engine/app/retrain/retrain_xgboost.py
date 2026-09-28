"""XGBoost 三组模型统一重训练：Code / History / Fusion。

公平性约束：
    - 三组共用同一批样本、同一个固化 split（results/final_experiment_split.json），
      仅特征列不同（FEATURE_GROUPS 切片）；
    - 只在 train 段训练，在 test 段评估；val 段不参与（XGBoost 无早停需求），
      但 val 仍是统一 split 的组成部分，不重新划分；
    - scale_pos_weight 只按 train 段正负比计算；
    - 超参沿用 xgboost_trainer.BASELINE_PARAMS，不做自动调参；
    - 版本号 = max(文件, model_info) + 1，文件已存在即拒绝覆盖。
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.core.logger import get_logger
from app.model import model_evaluator, xgboost_trainer
from app.retrain.retrain_config import (
    MODELS_DIR,
    RANDOM_SEED,
    RETRAINED_XGB_JSON,
    SPLIT_STRATEGY,
    XGB_GROUP_SPECS,
)
from app.retrain.unified_data import UnifiedSample
from app.schemas.model_schema import FEATURE_GROUPS, FEATURE_NAMES

logger = get_logger(__name__)


class RetrainError(RuntimeError):
    """重训练失败（版本冲突 / 数据非法等）。"""


@dataclass
class XgbRetrainRecord:
    display_name: str
    model_code: str
    feature_group: str
    version: str
    metrics: dict
    model_path: str
    train_samples: int
    val_samples: int
    test_samples: int
    scale_pos_weight: float
    train_time_ms: int
    model_info_id: Optional[int] = None


# ---------------------------------------------------------------
# 特征矩阵（15 列固定顺序）
# ---------------------------------------------------------------

def build_feature_matrix(
    samples: List[UnifiedSample],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """输出 (X(n,15) float32, y int64, commit_ids int64)，顺序与 samples 一致。"""
    X = np.vstack([np.asarray(s.jit, dtype=np.float32) for s in samples])
    if X.shape[1] != len(FEATURE_NAMES):
        raise RetrainError(
            f"JIT 维度异常：expect {len(FEATURE_NAMES)} actual {X.shape[1]}"
        )
    bad = ~np.isfinite(X)
    if bad.any():
        raise RetrainError(f"JIT 特征存在 NaN/Inf 单元格 {int(bad.sum())} 个，拒绝训练")
    y = np.array([s.label for s in samples], dtype=np.int64)
    ids = np.array([s.commit_id for s in samples], dtype=np.int64)
    return X, y, ids


# ---------------------------------------------------------------
# 版本管理（文件 + model_info 双口径，绝不覆盖）
# ---------------------------------------------------------------

def next_xgb_version(
    model_code: str,
    models_dir: Path = MODELS_DIR,
    conn=None,
) -> int:
    pattern = re.compile(rf"{re.escape(model_code)}_v(\d+)\.json$", re.IGNORECASE)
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


def register_xgb_model_info(
    conn,
    *,
    display_name: str,
    model_code: str,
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
                display_name, model_code, "BASELINE", version, "XGBoost",
                str(file_path),
                "results/final_experiment_split.json + data/fusion(fusion_dataset.npz)",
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
# 单组训练
# ---------------------------------------------------------------

def train_one_group(
    *,
    display_name: str,
    model_code: str,
    feature_group: str,
    groups: Dict[str, List[UnifiedSample]],
    conn=None,
    models_dir: Path = MODELS_DIR,
    persist: bool = True,
    register_db: bool = True,
    seed: int = RANDOM_SEED,
) -> XgbRetrainRecord:
    started = perf_counter()
    group_key = feature_group.upper()
    group_cols = FEATURE_GROUPS[group_key]
    col_index = {name: i for i, name in enumerate(FEATURE_NAMES)}
    col_sel = [col_index[c] for c in group_cols]

    train_s, val_s, test_s = groups["train"], groups["val"], groups["test"]
    X_all, y_all, _ids = build_feature_matrix(train_s + val_s + test_s)
    n_tr, n_va = len(train_s), len(val_s)
    # 行序 = train + val + test，与分组严格对齐（val 不参与训练/评估）
    X_train = X_all[:n_tr][:, col_sel]
    y_train = y_all[:n_tr]
    X_test = X_all[n_tr + n_va:][:, col_sel]
    y_test = y_all[n_tr + n_va:]

    pos_tr, neg_tr = int((y_train == 1).sum()), int((y_train == 0).sum())
    if pos_tr == 0 or neg_tr == 0:
        raise RetrainError(f"{model_code}: train 段单一类别，拒绝训练")
    pos_te, neg_te = int((y_test == 1).sum()), int((y_test == 0).sum())
    if pos_te == 0 or neg_te == 0:
        raise RetrainError(f"{model_code}: test 段单一类别，指标无定义，拒绝输出")

    scale_pos_weight = round(neg_tr / pos_tr, 4)
    model = xgboost_trainer.train_classifier(
        X_train, y_train, random_state=seed, scale_pos_weight=scale_pos_weight
    )
    metrics_obj = model_evaluator.evaluate(model, X_test, y_test)
    metrics = metrics_obj.model_dump(mode="json")

    models_dir = Path(models_dir)
    version_int = next_xgb_version(model_code, models_dir, conn if (persist and register_db) else None)
    version = f"v{version_int}"
    file_path = models_dir / f"{model_code}_{version}.json"
    model_info_id = None
    if persist:
        if file_path.exists():
            raise RetrainError(f"模型文件已存在，拒绝覆盖：{file_path}")
        models_dir.mkdir(parents=True, exist_ok=True)
        xgboost_trainer.save_model(model, file_path)
        if register_db and conn is not None:
            desc = (
                f"{display_name} 统一重训练；{SPLIT_STRATEGY} seed={seed}；"
                f"特征={feature_group}({len(group_cols)}维)；"
                f"scale_pos_weight={scale_pos_weight}；test_f1={metrics['f1']:.4f}"
            )
            model_info_id = register_xgb_model_info(
                conn, display_name=display_name, model_code=model_code,
                version=version, file_path=file_path, train_samples=n_tr,
                metrics=metrics, description=desc,
            )
    elapsed_ms = int((perf_counter() - started) * 1000)
    logger.info(
        "retrained %s %s: test f1=%.4f roc=%s pr=%s file=%s",
        model_code, version, metrics["f1"] or 0.0,
        metrics["roc_auc"], metrics["pr_auc"], file_path,
    )
    return XgbRetrainRecord(
        display_name=display_name, model_code=model_code,
        feature_group=group_key, version=version, metrics=metrics,
        model_path=str(file_path), train_samples=n_tr, val_samples=n_va,
        test_samples=len(test_s), scale_pos_weight=scale_pos_weight,
        train_time_ms=elapsed_ms, model_info_id=model_info_id,
    )


def run_all_xgboost(
    groups: Dict[str, List[UnifiedSample]],
    *,
    conn=None,
    models_dir: Path = MODELS_DIR,
    persist: bool = True,
    register_db: bool = True,
    seed: int = RANDOM_SEED,
    detail_json: Path = RETRAINED_XGB_JSON,
) -> List[XgbRetrainRecord]:
    """顺序训练三组并写明细 JSON（不覆盖任何旧模型/旧结果）。"""
    records: List[XgbRetrainRecord] = []
    for display_name, model_code, group in XGB_GROUP_SPECS:
        rec = train_one_group(
            display_name=display_name, model_code=model_code,
            feature_group=group, groups=groups, conn=conn,
            models_dir=models_dir, persist=persist,
            register_db=register_db, seed=seed,
        )
        records.append(rec)

    if persist:
        payload = {
            "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "split_strategy": SPLIT_STRATEGY,
            "random_seed": seed,
            "split_source": "results/final_experiment_split.json",
            "note": "val 段不参与 XGBoost 训练与评估，但属于统一固化 split",
            "models": [
                {
                    "display_name": r.display_name,
                    "model_code": r.model_code,
                    "feature_group": r.feature_group,
                    "model_version": r.version,
                    "train_samples": r.train_samples,
                    "val_samples": r.val_samples,
                    "test_samples": r.test_samples,
                    "scale_pos_weight": r.scale_pos_weight,
                    "metrics": r.metrics,
                    "model_path": r.model_path,
                    "model_info_id": r.model_info_id,
                    "train_time_ms": r.train_time_ms,
                }
                for r in records
            ],
        }
        detail_json = Path(detail_json)
        detail_json.parent.mkdir(parents=True, exist_ok=True)
        with open(detail_json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        logger.info("retrained xgboost detail written: %s", detail_json)
    return records
