"""Checkpoint 保存 / 加载（best 按 Validation F1，last 每轮覆盖）。

目录布局（checkpoints/codebert_defect_best/）：
    model.pt             # 完整 state_dict（含全量微调后的 CodeBERT 主干）
    head_config.json     # 分类头结构 + 本地 base 模型目录
    training_config.json # 训练超参
    metrics.json         # 保存时的验证 / 测试指标
    tokenizer/           # 随 checkpoint 保存的分词器
"""

import json
from pathlib import Path
from typing import Optional

import torch

from app.core.logger import get_logger
from app.finetune.finetune_config import (
    BEST_CKPT_DIR,
    CODEBERT_LOCAL_DIR,
    METRICS_FILE,
    MODEL_HEAD_CONFIG_FILE,
    MODEL_WEIGHTS_FILE,
    TOKENIZER_DIR_NAME,
    TRAINING_CONFIG_FILE,
)
from app.finetune.model import CodeBertForDefectPrediction

logger = get_logger(__name__)


def _dump_json(path: Path, payload: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


def save_checkpoint(
    target_dir: Path,
    model: CodeBertForDefectPrediction,
    tokenizer,
    training_config: dict,
    metrics: Optional[dict] = None,
    base_model_dir: Optional[str] = None,
) -> Path:
    """保存完整微调 checkpoint（model.pt 含主干权重）。"""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    torch.save(model.state_dict(), target_dir / MODEL_WEIGHTS_FILE)
    tokenizer.save_pretrained(target_dir / TOKENIZER_DIR_NAME)

    _dump_json(target_dir / MODEL_HEAD_CONFIG_FILE, {
        "hidden_size": model.hidden_size,
        "num_labels": model.num_labels,
        "dropout": model._dropout_p,
        "max_length": int(training_config.get("max_length", 512)),
        "base_model_dir": str(base_model_dir or CODEBERT_LOCAL_DIR),
    })
    _dump_json(target_dir / TRAINING_CONFIG_FILE, training_config)
    if metrics is not None:
        _dump_json(target_dir / METRICS_FILE, metrics)

    logger.info("checkpoint saved: %s", target_dir)
    return target_dir


def load_checkpoint(
    target_dir: Path = BEST_CKPT_DIR,
    device: Optional[str] = None,
):
    """加载 checkpoint 用于评估 / 推理；返回 (model, tokenizer, head_config)。"""
    target_dir = Path(target_dir)
    weights_path = target_dir / MODEL_WEIGHTS_FILE
    if not weights_path.exists():
        raise FileNotFoundError(f"checkpoint 权重不存在：{weights_path}")

    with open(target_dir / MODEL_HEAD_CONFIG_FILE, "r", encoding="utf-8") as fh:
        head_config = json.load(fh)

    base_dir = head_config.get("base_model_dir", str(CODEBERT_LOCAL_DIR))
    model = CodeBertForDefectPrediction(
        model_dir=base_dir,
        num_labels=head_config["num_labels"],
        dropout=head_config["dropout"],
    )
    state_dict = torch.load(weights_path, map_location="cpu", weights_only=True)
    model.load_state_dict(state_dict)

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    model.eval()

    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(
        target_dir / TOKENIZER_DIR_NAME, local_files_only=True
    )
    logger.info("checkpoint loaded: %s (device=%s)", target_dir, device)
    return model, tokenizer, head_config
