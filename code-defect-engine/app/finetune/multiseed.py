"""CodeBERT Semantic Baseline 多 seed 稳定性实验。

- 种子：42 / 52 / 62 / 72 / 82，每个 seed 独立做分层 70/15/15；
- 仅用于稳定性分析，不保存生产模型、不写 model_info（主模型固定 seed=42）；
- 同一 seed 内 StandardScaler 只 fit train，class_weight 只看 train，
  test 标签不参与任何环节，杜绝未来信息泄漏；
- embedding 对所有划分相同（同一冻结模型 + 同一文本 + 缓存复用）。

输出：results/codebert_semantic_multiseed.json / .csv
"""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from app.core.logger import get_logger
from app.finetune.data_source import load_dataset_json
from app.finetune.finetune_config import (
    MULTISEED_CSV,
    MULTISEED_JSON,
    MULTISEED_SEEDS,
    SEMANTIC_DIM,
)
from app.finetune.semantic_baseline import (
    SemanticBaselineError,
    evaluate_proba,
    make_pipeline,
)
from app.finetune.semantic_cache import get_or_generate_embeddings
from app.finetune.splitting import stratified_split

logger = get_logger(__name__)

_METRIC_KEYS = ("precision", "recall", "f1", "roc_auc", "pr_auc")


def run_multiseed(
    seeds: List[int] = MULTISEED_SEEDS,
    *,
    encoder=None,
    persist: bool = True,
    json_path: Path = MULTISEED_JSON,
    csv_path: Path = MULTISEED_CSV,
    dataset_json=None,
) -> dict:
    samples = [s for s in load_dataset_json(dataset_json) if s.text.strip()]

    # embedding 只提取一次（与划分无关）；缓存命中后多 seed 零 GPU 开销
    X_all, stats = get_or_generate_embeddings(samples, encoder=encoder)
    by_id = {s.commit_id: i for i, s in enumerate(samples)}

    rows: List[dict] = []
    for seed in seeds:
        split = stratified_split(samples, seed=seed)
        tr_idx = [by_id[s.commit_id] for s in split.train]
        te_idx = [by_id[s.commit_id] for s in split.test]
        X_train, X_test = X_all[tr_idx], X_all[te_idx]
        y_train = np.array([s.label for s in split.train], dtype=np.int64)
        y_test = np.array([s.label for s in split.test], dtype=np.int64)

        # 每个 seed 独立全新 pipeline：scaler 仅 fit 该 seed 的 train
        pipeline = make_pipeline(random_state=seed)
        pipeline.fit(X_train, y_train)
        m = evaluate_proba(pipeline, X_test, y_test, f"seed={seed} test")
        rows.append({
            "seed": seed,
            "train_count": len(split.train),
            "val_count": len(split.val),
            "test_count": len(split.test),
            **{k: m[k] for k in _METRIC_KEYS},
            "accuracy": m["accuracy"],
            "confusion_matrix": m["confusion_matrix"],
        })
        logger.info("multiseed seed=%d test f1=%.4f roc=%.4f pr=%.4f",
                    seed, m["f1"], m["roc_auc"], m["pr_auc"])

    summary = {}
    for k in ("accuracy",) + _METRIC_KEYS:
        values = np.array([float(r[k]) for r in rows if r[k] is not None])
        summary[k] = {
            "mean": round(float(values.mean()), 6),
            "std": round(float(values.std(ddof=0)), 6),
            "values": [round(float(v), 6) for v in values],
        }

    result = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "purpose": "stability_analysis_only_no_production_model",
        "seeds": list(seeds),
        "sample_count": len(samples),
        "embedding_dimension": SEMANTIC_DIM,
        "embedding_cache": stats.as_dict(),
        "leakage_controls": [
            "StandardScaler.fit 仅使用各 seed 的 train",
            "class_weight=balanced 仅依据 train 标签",
            "test 不参与 embedding 之外的任何拟合（embedding 为无监督冻结模型）",
        ],
        "per_seed": rows,
        "summary": summary,
    }

    if persist:
        json_path = Path(json_path)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)

        with open(Path(csv_path), "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow([
                "seed", "train_count", "val_count", "test_count",
                "accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc",
            ])
            for r in rows:
                writer.writerow([
                    r["seed"], r["train_count"], r["val_count"], r["test_count"],
                    r["accuracy"], r["precision"], r["recall"],
                    r["f1"], r["roc_auc"], r["pr_auc"],
                ])
        logger.info("multiseed results written: %s", json_path)

    return result
