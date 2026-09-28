"""CodeBERT 两模型统一重训练（严格复用既有训练代码，不重写 trainer）。

1) CodeBERT Fine-tuning：
   - 直接调用 app.finetune.trainer.train_model，保留 AMP / AdamW /
     linear warmup / 类别权重（只按 train）/ Early Stopping / best by Val F1；
   - 模型与分词器全部 local_files_only=True 离线加载 models/codebert-base；
   - 正式训练强制 CUDA（force_gpu=True），无 GPU 显式停止不静默降级；
   - 新 checkpoint 目录 codebert_defect_final_{best,last}，绝不覆盖旧目录；
   - 训练后从 final best checkpoint 在统一 test 段评估，输出新指标文件。

2) CodeBERT Semantic LogisticRegression：
   - 直接调用 semantic_baseline.run_semantic_experiment，仅传入新的统一
     dataset / split / 新产物路径；StandardScaler 只 fit train，
     embedding 冻结缓存复用，版本号自增（v2），不覆盖 v1。
"""

import csv
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from app.core.logger import get_logger
from app.finetune.finetune_config import (
    CODEBERT_LOCAL_DIR,
    SEMANTIC_MODEL_CODE,
    TrainArgs,
)
from app.finetune.metrics import compute_classification_metrics
from app.finetune.model import CodeBertForDefectPrediction
from app.finetune.semantic_baseline import run_semantic_experiment
from app.finetune.torch_dataset import CommitTorchDataset, load_tokenizer, make_loader
from app.finetune.trainer import train_model
from app.retrain.final_split import commit_samples_from_groups
from app.retrain.retrain_config import (
    FINAL_DATASET_JSON,
    FINAL_FT_BEST_DIR,
    FINAL_FT_LAST_DIR,
    FINAL_FT_PREDICTIONS_CSV,
    FINAL_FT_TEST_METRICS_JSON,
    FINAL_SPLIT_JSON,
    FINETUNE_MODEL_CODE,
    FINETUNE_MODEL_NAME,
    MODELS_DIR,
    RANDOM_SEED,
    RETRAINED_CODEBERT_COMPARISON_JSON,
    RETRAINED_SEMANTIC_CSV,
    RETRAINED_SEMANTIC_JSON,
    SPLIT_STRATEGY,
)
from app.retrain.unified_data import UnifiedSample

logger = get_logger(__name__)


class CodebertRetrainError(RuntimeError):
    """CodeBERT 重训练失败（checkpoint 已存在 / 分组非法等）。"""


# ---------------------------------------------------------------
# Fine-tuning 版本与 model_info
# ---------------------------------------------------------------

def next_finetune_version(conn, model_code: str = FINETUNE_MODEL_CODE) -> int:
    max_v = 0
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


def register_finetune_model_info(
    conn,
    *,
    version: str,
    best_dir: Path,
    train_samples: int,
    metrics: dict,
    best_epoch: int,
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
                FINETUNE_MODEL_NAME, FINETUNE_MODEL_CODE, "SEMANTIC", version,
                "Transformers (PyTorch)",
                str(best_dir),
                "data/finetune/commit_dataset_final.json + results/final_experiment_split.json",
                train_samples,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                metrics["precision"], metrics["recall"], metrics["f1"],
                metrics["roc_auc"], metrics["pr_auc"],
                f"{SPLIT_STRATEGY} seed={RANDOM_SEED}; AMP+AdamW+warmup+class_weight; "
                f"early stopping on val F1; best_epoch={best_epoch}; "
                f"test_f1={metrics['f1']:.4f}",
            ),
        )
        conn.commit()
        return cur.lastrowid


# ---------------------------------------------------------------
# Fine-tuning 重训练（复用 trainer）
# ---------------------------------------------------------------

def run_finetune_retrain(
    groups: Dict[str, List[UnifiedSample]],
    *,
    conn=None,
    best_dir: Path = FINAL_FT_BEST_DIR,
    last_dir: Path = FINAL_FT_LAST_DIR,
    metrics_json: Path = FINAL_FT_TEST_METRICS_JSON,
    predictions_csv: Path = FINAL_FT_PREDICTIONS_CSV,
    args: Optional[TrainArgs] = None,
    force_gpu: bool = True,
    model_dir: Optional[str] = None,
    persist: bool = True,
    register_db: bool = True,
) -> dict:
    """在统一 split 上重训 CodeBERT 全量微调模型并评估 test 段。"""
    import torch
    import torch.nn as nn

    from app.finetune.predictor import DefectPredictor
    from app.finetune.trainer import evaluate_model

    best_dir, last_dir = Path(best_dir), Path(last_dir)
    if persist and (best_dir / "model.pt").exists():
        raise CodebertRetrainError(
            f"final best checkpoint 已存在，拒绝覆盖：{best_dir}"
        )

    cs_groups = commit_samples_from_groups(groups)
    train_samples, val_samples, test_samples = (
        cs_groups["train"], cs_groups["val"], cs_groups["test"]
    )
    for name, part in (("train", train_samples), ("val", val_samples), ("test", test_samples)):
        n_pos = sum(1 for s in part if s.label == 1)
        if n_pos == 0 or n_pos == len(part):
            raise CodebertRetrainError(f"{name} 段单一类别，无法训练/评估")

    args = args or TrainArgs()
    # 本阶段保留并启用 Early Stopping（按 Val F1，patience 默认 2）；
    # AMP / AdamW / warmup / class weight 均为 trainer 既有默认逻辑，不改动。
    args.early_stopping = True
    args.seed = RANDOM_SEED

    tokenizer = load_tokenizer(model_dir)
    model = CodeBertForDefectPrediction(
        model_dir=model_dir, num_labels=args.num_labels, dropout=args.dropout
    )
    train_loader = make_loader(
        CommitTorchDataset(train_samples, tokenizer, args.max_length),
        batch_size=args.batch_size, shuffle=True,
    )
    val_loader = make_loader(
        CommitTorchDataset(val_samples, tokenizer, args.max_length),
        batch_size=args.batch_size, shuffle=False,
    )

    history = train_model(
        model=model,
        tokenizer=tokenizer,
        train_loader=train_loader,
        val_loader=val_loader,
        train_samples=train_samples,
        args=args,
        best_dir=best_dir,
        last_dir=last_dir,
        force_gpu=force_gpu,
    )
    best_rec = max(history, key=lambda r: r.val_metrics["f1"])
    best_epoch = best_rec.epoch
    del model
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    # 校正 checkpoint 元数据中的 base_model_dir：trainer 保存时默认记录
    # 内置 CODEBERT_LOCAL_DIR，而本次实际加载目录由编排层 model_dir 决定
    # （生产环境两者相同；离线/测试注入时必须指向真实加载的目录，否则权重形状不匹配）。
    actual_base_dir = str(Path(model_dir) if model_dir else CODEBERT_LOCAL_DIR)
    for ckpt_dir in (best_dir, last_dir):
        head_cfg_path = Path(ckpt_dir) / "head_config.json"
        if head_cfg_path.exists():
            with open(head_cfg_path, "r", encoding="utf-8") as fh:
                head_cfg = json.load(fh)
            head_cfg["base_model_dir"] = actual_base_dir
            with open(head_cfg_path, "w", encoding="utf-8") as fh:
                json.dump(head_cfg, fh, ensure_ascii=False, indent=2)

    # 从 final best checkpoint 评估统一 test 段
    predictor = DefectPredictor(best_dir)
    test_loader = make_loader(
        CommitTorchDataset(test_samples, predictor.tokenizer, predictor.max_length),
        batch_size=args.batch_size, shuffle=False,
    )
    criterion = nn.CrossEntropyLoss()
    _loss, y_true, y_pred, probs = evaluate_model(
        predictor.model, test_loader, criterion, predictor.device,
        use_amp=(predictor.device.type == "cuda"),
    )
    metrics = compute_classification_metrics(y_true, y_pred, probs)

    result = {
        "model_name": FINETUNE_MODEL_NAME,
        "model_code": FINETUNE_MODEL_CODE,
        "split_strategy": SPLIT_STRATEGY,
        "random_seed": RANDOM_SEED,
        "split_source": "results/final_experiment_split.json",
        "train_count": len(train_samples),
        "val_count": len(val_samples),
        "test_count": len(test_samples),
        "best_epoch": best_epoch,
        "epochs_run": len(history),
        "train_args": args.as_dict(),
        "metrics": metrics,
        "best_checkpoint_dir": str(best_dir),
        "last_checkpoint_dir": str(last_dir),
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    version = f"v{next_finetune_version(conn)}" if (persist and register_db and conn) else None
    if persist:
        metrics_json = Path(metrics_json)
        metrics_json.parent.mkdir(parents=True, exist_ok=True)
        with open(metrics_json, "w", encoding="utf-8") as fh:
            json.dump(metrics, fh, ensure_ascii=False, indent=2)
        predictions_csv = Path(predictions_csv)
        with open(predictions_csv, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                ["commit_id", "true_label", "predicted_label", "defect_probability"]
            )
            for s, yp, p in zip(test_samples, y_pred, probs):
                writer.writerow([s.commit_id, s.label, yp, f"{p:.6f}"])
        result["metrics_path"] = str(metrics_json)
        result["predictions_path"] = str(predictions_csv)

        if register_db and conn is not None:
            result["version"] = version
            result["model_info_id"] = register_finetune_model_info(
                conn, version=version, best_dir=best_dir,
                train_samples=len(train_samples), metrics=metrics,
                best_epoch=best_epoch,
            )
    logger.info(
        "fine-tuning retrain done: best_epoch=%d test f1=%.4f roc=%s",
        best_epoch, metrics["f1"], metrics["roc_auc"],
    )
    return result


# ---------------------------------------------------------------
# Semantic LogisticRegression 重训练（复用 run_semantic_experiment）
# ---------------------------------------------------------------

def run_semantic_lr_retrain(
    *,
    conn=None,
    dataset_json: Path = FINAL_DATASET_JSON,
    split_json: Path = FINAL_SPLIT_JSON,
    models_dir: Path = MODELS_DIR,
    experiment_json: Path = RETRAINED_SEMANTIC_JSON,
    experiment_csv: Path = RETRAINED_SEMANTIC_CSV,
    comparison_json: Path = RETRAINED_CODEBERT_COMPARISON_JSON,
    finetune_metrics_json: Path = FINAL_FT_TEST_METRICS_JSON,
    seed: int = RANDOM_SEED,
    register_db: bool = True,
) -> dict:
    """Frozen CodeBERT 768d + StandardScaler + LR，统一 split 上重训（新版本）。"""
    result = run_semantic_experiment(
        seed=seed,
        encoder=None,           # 缓存优先；未命中自动构建冻结编码器
        persist=True,
        register_db=register_db,
        conn=conn,
        models_dir=Path(models_dir),
        dataset_json=Path(dataset_json),
        split_json=Path(split_json),
        experiment_json=Path(experiment_json),
        experiment_csv=Path(experiment_csv),
        comparison_json=Path(comparison_json),
        finetune_metrics_json=Path(finetune_metrics_json),
    )
    return {
        "model_name": "CodeBERT Semantic LogisticRegression",
        "model_code": SEMANTIC_MODEL_CODE,
        "version": f"v{result.version}",
        "metrics": result.metrics,
        "val_metrics": result.val_metrics,
        "model_path": result.model_path,
        "cache": result.cache_stats,
        "groups": result.groups,
    }
