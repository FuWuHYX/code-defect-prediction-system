"""CodeBERT Semantic Baseline：Frozen CodeBERT(768 CLS) → LogisticRegression。

公平性 / 防泄漏：
    - 样本、文本、train/val/test Commit ID 与 Fine-tuning 完全一致
      （data/finetune/commit_dataset.json + results/experiment_split.json）；
    - CodeBERT 完全冻结，只前向提取 768 维 CLS（复用 semantic_cache）；
    - StandardScaler 只在 train 上 fit，class_weight 只依据 train 标签，
      test 全程不参与任何参数学习；
    - LR 超参固定（max_iter=2000, class_weight=balanced, lbfgs），
      不做自动调参，seed=42 为主实验。

产物：
    models/codebert-semantic-lr_vN.joblib（+ .meta.json，版本递增不覆盖）
    results/codebert_semantic_experiment.json/.csv
    results/codebert_model_comparison.json
    model_info 新增一行（model_code=CODEBERT_SEMANTIC_LR，不改表结构）
"""

import csv
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Dict, List, Optional

import numpy as np

from app.core.config import BASE_DIR
from app.core.logger import get_logger
from app.finetune.data_source import load_dataset_json
from app.finetune.finetune_config import (
    MODEL_COMPARISON_JSON,
    SEMANTIC_DIM,
    SEMANTIC_EMBEDDING_VERSION,
    SEMANTIC_EXPERIMENT_CSV,
    SEMANTIC_EXPERIMENT_JSON,
    SEMANTIC_FRAMEWORK,
    SEMANTIC_MODEL_CODE,
    SEMANTIC_MODEL_NAME,
    SEMANTIC_MODEL_TYPE,
    SEMANTIC_POOLING,
    SMALL_DATASET_THRESHOLD,
    TEST_METRICS_JSON,
)
from app.finetune.metrics import compute_classification_metrics
from app.finetune.semantic_cache import EmbeddingBuildStats, get_or_generate_embeddings
from app.finetune.split_manifest import load_split_ids

logger = get_logger(__name__)

MODELS_DIR = BASE_DIR / "models"
_VERSION_RE = re.compile(r"codebert-semantic-lr_v(\d+)\.joblib$", re.IGNORECASE)
_METRIC_KEYS = ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc")


class SemanticBaselineError(RuntimeError):
    """Semantic baseline 训练 / 评估失败（单类别、维度异常等）。"""


# ---------------------------------------------------------------
# 模型 / 评估
# ---------------------------------------------------------------

def make_pipeline(random_state: int = 42):
    """StandardScaler(只fit train) + LogisticRegression，固定超参不调参。"""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    return Pipeline([
        ("scaler", StandardScaler()),
        ("logreg", LogisticRegression(
            max_iter=2000,
            class_weight="balanced",
            random_state=random_state,
        )),
    ])


def _assert_both_classes(y, part: str) -> None:
    classes = np.unique(np.asarray(y))
    if len(classes) < 2:
        raise SemanticBaselineError(
            f"{part}仅包含单一类别（{classes.tolist()}），ROC-AUC/PR-AUC 无定义，"
            "拒绝输出伪造指标"
        )


def evaluate_proba(pipeline, X, y, part: str = "test") -> dict:
    """与 Fine-tuning 完全相同的指标函数；test 单类别直接报错。"""
    _assert_both_classes(y, part)
    probs = pipeline.predict_proba(X)[:, 1]
    preds = pipeline.predict(X)
    return compute_classification_metrics(y, preds, probs)


# ---------------------------------------------------------------
# 样本分组
# ---------------------------------------------------------------

def load_grouped_samples(dataset_json=None, split_json=None):
    """按统一 split 的 Commit ID 把样本分成 train/val/test。"""
    samples = [s for s in load_dataset_json(dataset_json) if s.text.strip()]
    ids = load_split_ids(split_json)
    by_id = {s.commit_id: s for s in samples}
    groups = {}
    for name in ("train", "val", "test"):
        missing = [cid for cid in ids[name] if cid not in by_id]
        if missing:
            raise SemanticBaselineError(f"split 中的 commit 在数据集缺失：{missing[:5]}")
        groups[name] = [by_id[cid] for cid in ids[name]]
    return groups


# ---------------------------------------------------------------
# 版本管理（文件 + model_info 双口径，绝不覆盖）
# ---------------------------------------------------------------

def next_version(models_dir: Path = MODELS_DIR, conn=None) -> int:
    max_v = 0
    if Path(models_dir).exists():
        for f in Path(models_dir).iterdir():
            m = _VERSION_RE.search(f.name)
            if m:
                max_v = max(max_v, int(m.group(1)))
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT model_version FROM model_info WHERE model_code = %s",
                (SEMANTIC_MODEL_CODE,),
            )
            for row in cur.fetchall():
                m = re.fullmatch(r"v(\d+)", str(row["model_version"]))
                if m:
                    max_v = max(max_v, int(m.group(1)))
    return max_v + 1


def model_paths(version: int, models_dir: Path = MODELS_DIR):
    stem = f"codebert-semantic-lr_v{version}"
    return {
        "joblib": Path(models_dir) / f"{stem}.joblib",
        "meta": Path(models_dir) / f"{stem}.meta.json",
    }


# ---------------------------------------------------------------
# model_info 写入（不改表结构；不触碰占位行与其它模型）
# ---------------------------------------------------------------

def register_model_info(
    conn, *, version: int, file_path: Path, train_samples: int,
    metrics: dict, description: str, train_dataset: str,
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
                SEMANTIC_MODEL_NAME, SEMANTIC_MODEL_CODE, SEMANTIC_MODEL_TYPE,
                f"v{version}", SEMANTIC_FRAMEWORK,
                str(file_path), train_dataset, train_samples,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                metrics["precision"], metrics["recall"], metrics["f1"],
                metrics["roc_auc"], metrics["pr_auc"],
                description,
            ),
        )
        conn.commit()
        return cur.lastrowid


# ---------------------------------------------------------------
# 实验文件
# ---------------------------------------------------------------

def _write_experiment_csv(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(list(row.keys()))
        writer.writerow([row[k] for k in row.keys()])


def build_comparison(semantic_metrics: dict, finetune_metrics_json=TEST_METRICS_JSON,
                     path=MODEL_COMPARISON_JSON) -> Optional[dict]:
    """客观数值对比（不输出主观结论）；Fine-tuning 指标文件缺失则跳过。"""
    ft_path = Path(finetune_metrics_json)
    if not ft_path.exists():
        logger.warning("fine-tuning metrics not found, skip comparison: %s", ft_path)
        return None
    with open(ft_path, "r", encoding="utf-8") as fh:
        ft = json.load(fh)

    comparison = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "same_test_set": True,
        "test_commit_source": "results/experiment_split.json",
        "models": {
            "CodeBERT Fine-tuning": {k: ft.get(k) for k in _METRIC_KEYS},
            "CodeBERT Semantic LogisticRegression": {
                k: semantic_metrics.get(k) for k in _METRIC_KEYS
            },
        },
        "absolute_difference_semantic_minus_finetuning": {
            k: (
                None
                if semantic_metrics.get(k) is None or ft.get(k) is None
                else round(float(semantic_metrics[k]) - float(ft[k]), 6)
            )
            for k in _METRIC_KEYS
        },
        "confusion_matrices": {
            "fine_tuning": ft.get("confusion_matrix"),
            "semantic_lr": semantic_metrics.get("confusion_matrix"),
        },
        "note": "仅记录客观数值与差异，不作优劣判断；测试集仅 10 个样本，指标方差大。",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(comparison, fh, ensure_ascii=False, indent=2)
    return comparison


# ---------------------------------------------------------------
# 主实验
# ---------------------------------------------------------------

@dataclass
class SemanticExperimentResult:
    version: int
    metrics: dict
    val_metrics: dict
    model_path: str
    cache_stats: dict
    groups: dict


def run_semantic_experiment(
    *,
    seed: int = 42,
    encoder=None,
    persist: bool = True,
    register_db: bool = True,
    models_dir: Path = MODELS_DIR,
    experiment_json: Path = SEMANTIC_EXPERIMENT_JSON,
    experiment_csv: Path = SEMANTIC_EXPERIMENT_CSV,
    comparison_json: Path = MODEL_COMPARISON_JSON,
    dataset_json=None,
    split_json=None,
    conn=None,
    finetune_metrics_json=TEST_METRICS_JSON,
) -> SemanticExperimentResult:
    started = perf_counter()

    groups = load_grouped_samples(dataset_json, split_json)
    n_train = len(groups["train"])
    if n_train < SMALL_DATASET_THRESHOLD:
        logger.warning(
            "Dataset size is too small for statistically reliable deep-learning "
            "evaluation. (labeled train=%d, threshold=%d; 仅提示，不阻止训练)",
            n_train, SMALL_DATASET_THRESHOLD,
        )

    # 1) 冻结向量（缓存优先；embedding 内容对任何 split 都相同，先于划分计算）
    ordered = groups["train"] + groups["val"] + groups["test"]
    X_all, stats = get_or_generate_embeddings(ordered, encoder=encoder)
    n_tr, n_va = len(groups["train"]), len(groups["val"])
    X_train, X_val, X_test = X_all[:n_tr], X_all[n_tr:n_tr + n_va], X_all[n_tr + n_va:]
    y_train = np.array([s.label for s in groups["train"]], dtype=np.int64)
    y_val = np.array([s.label for s in groups["val"]], dtype=np.int64)
    y_test = np.array([s.label for s in groups["test"]], dtype=np.int64)
    _assert_both_classes(y_train, "train")
    _assert_both_classes(y_val, "val")
    _assert_both_classes(y_test, "test")

    # 2) Scaler 只 fit train + LR（无自动调参）
    pipeline = make_pipeline(random_state=seed)
    pipeline.fit(X_train, y_train)
    test_metrics = evaluate_proba(pipeline, X_test, y_test, "test")
    val_metrics = evaluate_proba(pipeline, X_val, y_val, "val")

    # 3) 版本号在保存前一次性确定（文件 + model_info 双口径取 max），绝不覆盖
    models_dir = Path(models_dir)
    own_conn = None
    if persist and register_db and conn is None:
        from app.finetune.data_source import connect_db
        own_conn = connect_db()
    version_conn = own_conn or conn if (persist and register_db) else None
    try:
        version = next_version(models_dir, conn=version_conn)
        paths = model_paths(version, models_dir)
        meta = {
            "model_name": SEMANTIC_MODEL_NAME,
            "model_code": SEMANTIC_MODEL_CODE,
            "model_type": SEMANTIC_MODEL_TYPE,
            "version": f"v{version}",
            "framework": SEMANTIC_FRAMEWORK,
            "embedding_model": "microsoft/codebert-base (frozen)",
            "embedding_dimension": SEMANTIC_DIM,
            "pooling": SEMANTIC_POOLING,
            "embedding_version": SEMANTIC_EMBEDDING_VERSION,
            "train_samples": n_tr,
            "val_samples": n_va,
            "test_samples": len(groups["test"]),
            "random_seed": seed,
            "class_weight": "balanced",
            "logistic_regression": {
                "max_iter": 2000, "class_weight": "balanced", "random_state": seed,
                "solver": "lbfgs(default)", "penalty": "l2(default)",
            },
            "metrics": {"test": test_metrics, "val": val_metrics},
            "created_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        model_id = None
        if persist:
            import joblib

            models_dir.mkdir(parents=True, exist_ok=True)
            if paths["joblib"].exists():
                raise SemanticBaselineError(f"模型文件已存在，拒绝覆盖：{paths['joblib']}")
            joblib.dump(pipeline, paths["joblib"])
            with open(paths["meta"], "w", encoding="utf-8") as fh:
                json.dump(meta, fh, ensure_ascii=False, indent=2)
            logger.info("semantic baseline saved: %s", paths["joblib"])

        # 4) model_info 写入（不改表结构；只 INSERT 新行）
        if persist and register_db:
            desc = (
                f"Frozen CodeBERT CLS 768d + StandardScaler + LogisticRegression; "
                f"70/15/15 stratified seed={seed}; val_f1={val_metrics['f1']:.4f}"
            )
            model_id = register_model_info(
                version_conn, version=version, file_path=paths["joblib"],
                train_samples=n_tr, metrics=test_metrics, description=desc,
                train_dataset="data/finetune/commit_dataset.json + results/experiment_split.json",
            )
    finally:
        if own_conn is not None:
            own_conn.close()

    # 5) 实验 json/csv + 对比
    all_samples = groups["train"] + groups["val"] + groups["test"]
    pos = sum(1 for s in all_samples if s.label == 1)
    neg = sum(1 for s in all_samples if s.label == 0)
    record = {
        "model_name": SEMANTIC_MODEL_NAME,
        "model_code": SEMANTIC_MODEL_CODE,
        "version": f"v{version}",
        "model_info_id": model_id,
        "generated_time": meta["created_time"],
        "dataset_stats": {
            "total": len(all_samples), "positive": pos, "negative": neg,
        },
        "split_strategy": "STRATIFIED_70_15_15",
        "random_seed": seed,
        "train_count": n_tr, "val_count": n_va, "test_count": len(groups["test"]),
        "embedding_model": "microsoft/codebert-base (frozen)",
        "embedding_dimension": SEMANTIC_DIM,
        "pooling": SEMANTIC_POOLING,
        "embedding_version": SEMANTIC_EMBEDDING_VERSION,
        "cache": stats.as_dict() if isinstance(stats, EmbeddingBuildStats) else dict(stats),
        "logistic_regression": meta["logistic_regression"],
        "metrics": test_metrics,
        "val_metrics": val_metrics,
        "model_path": str(paths["joblib"]),
        "meta_path": str(paths["meta"]),
        "runtime_seconds": round(perf_counter() - started, 3),
    }
    if persist:
        experiment_json.parent.mkdir(parents=True, exist_ok=True)
        with open(experiment_json, "w", encoding="utf-8") as fh:
            json.dump(record, fh, ensure_ascii=False, indent=2)
        cm = test_metrics["confusion_matrix"]
        _write_experiment_csv(Path(experiment_csv), {
            "version": f"v{version}",
            "total": len(all_samples), "positive": pos, "negative": neg,
            "train_count": n_tr, "val_count": n_va, "test_count": len(groups["test"]),
            "cache_hit": record["cache"]["cache_hit"],
            "cache_miss": record["cache"]["cache_miss"],
            "accuracy": test_metrics["accuracy"],
            "precision": test_metrics["precision"],
            "recall": test_metrics["recall"],
            "f1": test_metrics["f1"],
            "roc_auc": test_metrics["roc_auc"],
            "pr_auc": test_metrics["pr_auc"],
            "tn": cm["tn"], "fp": cm["fp"], "fn": cm["fn"], "tp": cm["tp"],
            "model_path": str(paths["joblib"]),
            "runtime_seconds": record["runtime_seconds"],
        })
        build_comparison(test_metrics, path=Path(comparison_json),
                         finetune_metrics_json=Path(finetune_metrics_json))

    return SemanticExperimentResult(
        version=version, metrics=test_metrics, val_metrics=val_metrics,
        model_path=str(paths["joblib"]), cache_stats=record["cache"],
        groups={k: [s.commit_id for s in v] for k, v in groups.items()},
    )
