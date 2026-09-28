"""训练级断点续训 checkpoint（区别于既有 model.pt 推理 checkpoint）。

checkpoint_*.pt 保存【完整训练状态】，字段：
    model_state_dict / optimizer_state_dict / scheduler_state_dict /
    scaler_state_dict（AMP GradScaler）/ current_epoch / steps_in_epoch /
    global_step / best_val_f1 / patience_counter /
    rng_random / rng_numpy / rng_torch / rng_torch_cuda（四路随机状态）/
    config（TrainArgs.as_dict + 扩展训练配置）/ dataset_version /
    split_version / history（已完成 epoch 的指标记录）

布局（checkpoints/<run_id>/）：
    checkpoint_last.pt        每次保存都覆盖（每 N step / 每 epoch / 中断）
    checkpoint_best.pt        Val F1 创新高时覆盖
    checkpoint_interrupt.pt   KeyboardInterrupt 时尽力保存一次

本模块与 app/finetune/checkpoint.py（model.pt 推理布局）互不影响；
正式微调两条产物都会继续生成，在线预测链路不受影响。
"""

import random
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import torch

from app.core.logger import get_logger

logger = get_logger(__name__)

RESUME_LAST_NAME = "checkpoint_last.pt"
RESUME_BEST_NAME = "checkpoint_best.pt"
RESUME_INTERRUPT_NAME = "checkpoint_interrupt.pt"


class ResumeStateError(RuntimeError):
    """checkpoint 缺失 / 损坏 / 不兼容。"""


def _snapshot_rng() -> dict:
    state = {
        "rng_random": random.getstate(),
        "rng_numpy": np.random.get_state(),
        "rng_torch": torch.get_rng_state(),
    }
    if torch.cuda.is_available():
        state["rng_torch_cuda"] = torch.cuda.get_rng_state_all()
    return state


def _restore_rng(state: dict) -> None:
    if state.get("rng_random") is not None:
        random.setstate(state["rng_random"])
    if state.get("rng_numpy") is not None:
        np.random.set_state(state["rng_numpy"])
    if state.get("rng_torch") is not None:
        torch.set_rng_state(state["rng_torch"])
    if state.get("rng_torch_cuda") is not None and torch.cuda.is_available():
        try:
            torch.cuda.set_rng_state_all(state["rng_torch_cuda"])
        except Exception as e:  # noqa: BLE001 - GPU 数量变化等场景容忍
            logger.warning("cuda rng restore skipped: %s", e)


def save_resume_checkpoint(
    path,
    *,
    model,
    optimizer,
    scheduler,
    scaler,
    current_epoch: int,
    steps_in_epoch: int,
    global_step: int,
    best_val_f1: float,
    patience_counter: int,
    config: Dict,
    history: List[dict],
    dataset_version: str = "",
    split_version: str = "",
) -> Path:
    """把完整训练状态写入单个 .pt 文件（原子写：临时文件 + replace）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "model_state_dict": model.state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "scheduler_state_dict": scheduler.state_dict(),
        "scaler_state_dict": scaler.state_dict(),
        "current_epoch": int(current_epoch),
        "steps_in_epoch": int(steps_in_epoch),
        "global_step": int(global_step),
        "best_val_f1": float(best_val_f1),
        "patience_counter": int(patience_counter),
        "config": config,
        "history": history,
        "dataset_version": dataset_version,
        "split_version": split_version,
        **_snapshot_rng(),
    }
    tmp = path.with_suffix(".pt.tmp")
    torch.save(payload, tmp)
    tmp.replace(path)
    logger.debug(
        "resume checkpoint saved: %s (epoch=%d step=%d)",
        path, current_epoch, global_step,
    )
    return path


def peek_checkpoint_info(path) -> Dict:
    """只读 checkpoint 元信息（不恢复任何状态，供 CLI 预检）。

    返回 {dataset_version, split_version, config, current_epoch,
    global_step, steps_in_epoch}；文件缺失 / 损坏抛 ResumeStateError。
    """
    path = Path(path)
    if not path.exists():
        raise ResumeStateError(f"checkpoint 不存在：{path}")
    try:
        state = torch.load(path, map_location="cpu", weights_only=False)
    except Exception as e:  # noqa: BLE001
        raise ResumeStateError(f"checkpoint 读取失败（文件损坏？）：{e}") from e
    return {
        "dataset_version": state.get("dataset_version", ""),
        "split_version": state.get("split_version", ""),
        "config": state.get("config", {}),
        "current_epoch": int(state.get("current_epoch", 0)),
        "global_step": int(state.get("global_step", 0)),
        "steps_in_epoch": int(state.get("steps_in_epoch", 0)),
    }


def load_resume_checkpoint(
    path,
    *,
    model,
    optimizer=None,
    scheduler=None,
    scaler=None,
    map_location="cpu",
) -> Dict:
    """恢复完整训练状态（模型/优化器/调度器/scaler/RNG/进度），返回元信息。

    epoch / global_step / best_val_f1 / patience_counter / history 从返回值取：
        {"current_epoch", "steps_in_epoch", "global_step", "best_val_f1",
         "patience_counter", "config", "dataset_version", "split_version",
         "history"}
    """
    path = Path(path)
    if not path.exists():
        raise ResumeStateError(f"checkpoint 不存在：{path}")
    try:
        state = torch.load(path, map_location=map_location, weights_only=False)
    except Exception as e:  # noqa: BLE001
        raise ResumeStateError(f"checkpoint 读取失败（文件损坏？）：{e}") from e

    for key in ("model_state_dict", "optimizer_state_dict", "current_epoch",
                "global_step"):
        if key not in state:
            raise ResumeStateError(
                f"checkpoint 缺少字段 {key}：{path} 不是本训练器生成的恢复点"
            )

    model.load_state_dict(state["model_state_dict"])
    if optimizer is not None and state.get("optimizer_state_dict"):
        optimizer.load_state_dict(state["optimizer_state_dict"])
    if scheduler is not None and state.get("scheduler_state_dict"):
        scheduler.load_state_dict(state["scheduler_state_dict"])
    if scaler is not None and state.get("scaler_state_dict") is not None:
        scaler.load_state_dict(state["scaler_state_dict"])
    _restore_rng(state)

    info = {
        "current_epoch": int(state["current_epoch"]),
        "steps_in_epoch": int(state.get("steps_in_epoch", 0)),
        "global_step": int(state["global_step"]),
        "best_val_f1": float(state.get("best_val_f1", -1.0)),
        "patience_counter": int(state.get("patience_counter", 0)),
        "config": state.get("config", {}),
        "dataset_version": state.get("dataset_version", ""),
        "split_version": state.get("split_version", ""),
        "history": state.get("history", []),
    }
    logger.info(
        "RESUME FROM: epoch=%d step_in_epoch=%d global_step=%d best_f1=%.4f (%s)",
        info["current_epoch"], info["steps_in_epoch"], info["global_step"],
        info["best_val_f1"], path,
    )
    return info


def continue_finetune_load(model, source, device: str = "cpu") -> Dict:
    """--continue-finetune：只加载【模型权重】，优化器全新开始。

    source 可以是：
        - 旧 checkpoint 目录（含 model.pt，推理布局）
        - 旧 checkpoint_*.pt（训练布局，只取 model_state_dict）
    返回元信息 dict（base 指向与来源说明），绝不修改 source 文件。
    """
    source = Path(source)
    if source.is_dir():
        weights = source / "model.pt"
        if not weights.exists():
            raise ResumeStateError(f"目录中缺少 model.pt：{source}")
        state_dict = torch.load(weights, map_location=device, weights_only=True)
        model.load_state_dict(state_dict)
        return {"base_model": str(source), "source_layout": "model.pt"}
    if source.is_file() and source.suffix == ".pt":
        state = torch.load(source, map_location=device, weights_only=False)
        if "model_state_dict" not in state:
            raise ResumeStateError(f"文件缺少 model_state_dict：{source}")
        model.load_state_dict(state["model_state_dict"])
        return {
            "base_model": str(source),
            "source_layout": "resume_checkpoint",
            "base_epoch": state.get("current_epoch"),
            "base_global_step": state.get("global_step"),
        }
    raise ResumeStateError(
        f"不支持的 continue-finetune 来源：{source}（需要目录(model.pt)或 .pt 文件）"
    )
