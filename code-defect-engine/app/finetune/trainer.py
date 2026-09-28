"""CodeBERT 全量微调训练器。

硬性约束：
    - 正式训练（含 smoke）必须有 CUDA GPU；无 CUDA 时打印明确警告并停止，
      绝不静默降级到 CPU 假训（force_gpu=True，仅单元测试可关闭）；
    - 模型严格离线加载；
    - AdamW + linear warmup、CrossEntropyLoss 类别权重（仅按训练集计算）、
      AMP 混合精度（可关）、梯度累积、梯度裁剪；
    - 按 Validation F1 保存 best，另存 last。
"""

import math
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

from app.core.logger import get_logger
from app.finetune.checkpoint import save_checkpoint
from app.finetune.finetune_config import (
    BEST_CKPT_DIR,
    LAST_CKPT_DIR,
    TrainArgs,
)
from app.finetune.metrics import compute_classification_metrics
from app.finetune.resume import (
    RESUME_BEST_NAME,
    RESUME_INTERRUPT_NAME,
    RESUME_LAST_NAME,
    load_resume_checkpoint,
    save_resume_checkpoint,
)

logger = get_logger(__name__)


class GpuUnavailableError(RuntimeError):
    """未检测到可用 CUDA GPU，按要求停止正式训练。"""


def require_gpu() -> torch.device:
    if not torch.cuda.is_available():
        raise GpuUnavailableError(
            "CUDA GPU is not available. CodeBERT full fine-tuning requires a CUDA GPU; "
            "training has been STOPPED (no silent CPU fallback). "
            "Please install the CUDA build of PyTorch and re-run scripts/check_gpu.py."
        )
    device = torch.device("cuda")
    logger.info(
        "CUDA ready: %s | torch=%s | cuda=%s",
        torch.cuda.get_device_name(0), torch.__version__, torch.version.cuda,
    )
    return device


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def compute_class_weights(samples, device: torch.device) -> torch.Tensor:
    """按训练集正负样本数计算 CE 权重：w_c = N / (2 * N_c)。"""
    n_pos = sum(1 for s in samples if s.label == 1)
    n_neg = sum(1 for s in samples if s.label == 0)
    if n_pos == 0 or n_neg == 0:
        raise ValueError("训练集必须同时包含正负样本才能计算类别权重")
    total = n_pos + n_neg
    weights = torch.tensor(
        [total / (2.0 * n_neg), total / (2.0 * n_pos)],
        dtype=torch.float32,
        device=device,
    )
    logger.info(
        "class weights: [normal=%.4f, defect=%.4f] (neg=%d pos=%d)",
        weights[0].item(), weights[1].item(), n_neg, n_pos,
    )
    return weights


@dataclass
class EpochRecord:
    epoch: int
    train_loss: float
    val_loss: float
    train_metrics: dict = field(default_factory=dict)
    val_metrics: dict = field(default_factory=dict)


class EarlyStopping:
    """按 Validation F1 的早停器：连续 patience 轮无严格提升即停止。

    不改变 best checkpoint 逻辑——best 仍由外部在 F1 创新高时保存。
    """

    def __init__(self, patience: int = 2, min_delta: float = 0.0):
        self.patience = int(patience)
        self.min_delta = float(min_delta)
        self.best_f1: Optional[float] = None
        self.counter = 0
        self.stopped = False

    def step(self, val_f1: float) -> bool:
        if self.best_f1 is None or val_f1 > self.best_f1 + self.min_delta:
            self.best_f1 = val_f1
            self.counter = 0
        else:
            self.counter += 1
            if self.counter >= self.patience:
                self.stopped = True
        return self.stopped


def _move(batch: dict, device: torch.device) -> dict:
    return {
        "input_ids": batch["input_ids"].to(device, non_blocking=True),
        "attention_mask": batch["attention_mask"].to(device, non_blocking=True),
        "labels": batch["labels"].to(device, non_blocking=True),
    }


@torch.no_grad()
def evaluate_model(
    model: nn.Module,
    loader: DataLoader,
    criterion: nn.Module,
    device: torch.device,
    use_amp: bool = True,
):
    """在 val/test 上计算 loss 并收集预测，返回 (avg_loss, y_true, y_pred, probs)。"""
    model.eval()
    amp_enabled = bool(use_amp and device.type == "cuda")
    total_loss = 0.0
    n_batches = 0
    y_true: List[int] = []
    y_pred: List[int] = []
    probs: List[float] = []

    for batch in loader:
        b = _move(batch, device)
        with torch.amp.autocast(device_type="cuda", enabled=amp_enabled):
            logits = model(b["input_ids"], b["attention_mask"])
            loss = criterion(logits, b["labels"])
        total_loss += float(loss.detach().cpu())
        n_batches += 1

        prob = torch.softmax(logits.detach().float(), dim=-1)[:, 1]
        pred = logits.detach().float().argmax(dim=-1)
        y_true.extend(b["labels"].detach().cpu().tolist())
        y_pred.extend(pred.cpu().tolist())
        probs.extend(prob.cpu().tolist())

    avg_loss = total_loss / max(1, n_batches)
    return avg_loss, y_true, y_pred, probs


def _record_to_dict(rec: EpochRecord) -> dict:
    return asdict(rec)


def _record_from_dict(d: dict) -> EpochRecord:
    return EpochRecord(
        epoch=int(d["epoch"]),
        train_loss=float(d["train_loss"]),
        val_loss=float(d["val_loss"]),
        train_metrics=dict(d.get("train_metrics", {})),
        val_metrics=dict(d.get("val_metrics", {})),
    )


def train_model(
    model,
    tokenizer,
    train_loader: DataLoader,
    val_loader: DataLoader,
    train_samples,
    args: TrainArgs,
    best_dir=BEST_CKPT_DIR,
    last_dir=LAST_CKPT_DIR,
    force_gpu: bool = True,
    run_dir: Optional[Path] = None,
    resume_path: Optional[Path] = None,
    save_every_steps: int = 0,
    save_every_epoch: int = 1,
    dataset_version: str = "",
    split_version: str = "",
) -> List[EpochRecord]:
    """执行训练循环；force_gpu=True 时强制 CUDA（正式训练 / smoke 入口）。

    断点续训（新增，不影响旧行为）：
        - run_dir 提供时保存训练级 checkpoint（checkpoint_last/best.pt）；
        - resume_path 提供时从完整状态恢复（optimizer/scheduler/scaler/RNG/
          epoch/global_step/best_f1/patience），从下一个 step/epoch 继续；
        - save_every_steps / save_every_epoch 控制周期保存；
        - KeyboardInterrupt 时尽力保存 checkpoint_interrupt.pt 后原样抛出。
    """
    if force_gpu:
        device = require_gpu()
    else:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    set_seed(args.seed)
    model.to(device)

    class_weights = compute_class_weights(train_samples, device)
    criterion = nn.CrossEntropyLoss(weight=class_weights)

    # AdamW：对权重做 weight_decay，bias/LayerNorm 不衰减
    no_decay = ("bias", "LayerNorm.weight")
    grouped = [
        {
            "params": [p for n, p in model.named_parameters()
                       if p.requires_grad and not any(nd in n for nd in no_decay)],
            "weight_decay": args.weight_decay,
        },
        {
            "params": [p for n, p in model.named_parameters()
                       if p.requires_grad and any(nd in n for nd in no_decay)],
            "weight_decay": 0.0,
        },
    ]
    optimizer = torch.optim.AdamW(grouped, lr=args.learning_rate)

    updates_per_epoch = math.ceil(len(train_loader) / args.grad_accum_steps)
    total_updates = updates_per_epoch * args.epochs
    warmup_steps = int(round(total_updates * args.warmup_ratio))

    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer,
        lambda step: min(1.0, step / float(max(1, warmup_steps)))
        if step < warmup_steps
        else max(
            0.0,
            (total_updates - step) / float(max(1, total_updates - warmup_steps)),
        ),
    )

    amp_enabled = bool(args.use_amp and device.type == "cuda")
    scaler = torch.amp.GradScaler("cuda", enabled=amp_enabled)

    # ---- 断点续训状态 ----
    start_epoch = 1
    steps_to_skip = 0
    global_step = 0
    best_f1 = -1.0
    early_stopper = EarlyStopping(patience=args.patience) if args.early_stopping else None
    history: List[EpochRecord] = []

    if resume_path is not None:
        state = load_resume_checkpoint(
            resume_path, model=model, optimizer=optimizer,
            scheduler=scheduler, scaler=scaler,
        )
        start_epoch = (
            state["current_epoch"]
            if state["steps_in_epoch"] > 0 else state["current_epoch"] + 1
        )
        steps_to_skip = state["steps_in_epoch"] if state["steps_in_epoch"] > 0 else 0
        global_step = state["global_step"]
        best_f1 = state["best_val_f1"]
        history = [_record_from_dict(d) for d in state.get("history", [])]
        if early_stopper is not None:
            early_stopper.best_f1 = best_f1
            early_stopper.counter = state.get("patience_counter", 0)
        print(
            "=" * 60
            + f"\nRESUME FROM:\n  epoch={state['current_epoch']}"
            f"  step_in_epoch={state['steps_in_epoch']}"
            f"  global_step={global_step}\n  best_val_f1={best_f1:.4f}"
            + ("\n" + "=" * 60)
        )

    training_config = args.as_dict()
    training_config.update(
        {
            "optimizer": "AdamW",
            "scheduler": "linear_with_warmup",
            "class_weights": class_weights.detach().cpu().tolist(),
            "total_updates": total_updates,
            "warmup_steps": warmup_steps,
        }
    )
    if run_dir is not None:
        run_dir = Path(run_dir)

    def _save_resume(name: str, epoch_done: int, steps_in_epoch: int,
                     *, best: bool = False):
        if run_dir is None:
            return
        save_resume_checkpoint(
            run_dir / name,
            model=model, optimizer=optimizer, scheduler=scheduler, scaler=scaler,
            current_epoch=epoch_done, steps_in_epoch=steps_in_epoch,
            global_step=global_step, best_val_f1=best_f1,
            patience_counter=(early_stopper.counter if early_stopper else 0),
            config=training_config,
            history=[_record_to_dict(r) for r in history],
            dataset_version=dataset_version, split_version=split_version,
        )
        if best:
            logger.info("resume best checkpoint updated: %s", run_dir / name)

    logger.info(
        "training start: epochs=%d lr=%g batch=%d accum=%d (eff=%d) "
        "updates=%d warmup=%d amp=%s device=%s start_epoch=%d "
        "save_every_steps=%d save_every_epoch=%d",
        args.epochs, args.learning_rate, args.batch_size, args.grad_accum_steps,
        args.batch_size * args.grad_accum_steps, total_updates, warmup_steps,
        amp_enabled, device, start_epoch, save_every_steps, save_every_epoch,
    )

    try:
        cur_epoch, cur_step = start_epoch - 1, 0
        for epoch in range(start_epoch, args.epochs + 1):
            model.train()
            optimizer.zero_grad()
            running_loss = 0.0
            n_steps = 0
            skipped = 0
            cur_epoch, cur_step = epoch, 0

            for step, batch in enumerate(train_loader, start=1):
                cur_step = step
                if skipped < steps_to_skip:
                    skipped += 1
                    continue
                b = _move(batch, device)
                with torch.amp.autocast(device_type="cuda", enabled=amp_enabled):
                    logits = model(b["input_ids"], b["attention_mask"])
                    loss = criterion(logits, b["labels"]) / args.grad_accum_steps

                scaler.scale(loss).backward()
                running_loss += float(loss.detach().cpu()) * args.grad_accum_steps
                n_steps += 1

                is_accum_boundary = (step % args.grad_accum_steps == 0)
                is_last = (step == len(train_loader))
                if is_accum_boundary or (is_last and step % args.grad_accum_steps != 0):
                    scaler.unscale_(optimizer)
                    torch.nn.utils.clip_grad_norm_(
                        model.parameters(), args.max_grad_norm
                    )
                    # 与 PyTorch 官方 AMP / HuggingFace Trainer 一致：
                    # 每个优化更新点固定推进一次 scheduler。AMP 极端溢出跳过
                    # optimizer.step 时 PyTorch 会给出一次性良性提示，不影响结果。
                    scaler.step(optimizer)
                    scaler.update()
                    scheduler.step()
                    optimizer.zero_grad()
                    global_step += 1

                    if (run_dir is not None and save_every_steps > 0
                            and global_step % save_every_steps == 0):
                        _save_resume(RESUME_LAST_NAME, epoch, step)

                if step % 10 == 0 or is_last:
                    logger.info(
                        "epoch %d/%d step %d/%d avg_loss=%.4f",
                        epoch, args.epochs, step, len(train_loader),
                        running_loss / max(1, n_steps),
                    )

            steps_to_skip = 0  # 仅首个恢复 epoch 跳步
            train_loss = running_loss / max(1, n_steps)

            # 训练集指标（每轮 P/R/F1；dropout 开启时为训练态评估，仅作训练监控）
            _, tr_true, tr_pred, tr_probs = evaluate_model(
                model, train_loader, criterion, device, use_amp=amp_enabled
            )
            train_metrics = compute_classification_metrics(tr_true, tr_pred, tr_probs)

            val_loss, y_true, y_pred, probs = evaluate_model(
                model, val_loader, criterion, device, use_amp=amp_enabled
            )
            val_metrics = compute_classification_metrics(y_true, y_pred, probs)
            record = EpochRecord(
                epoch=epoch,
                train_loss=train_loss,
                val_loss=val_loss,
                train_metrics=train_metrics,
                val_metrics=val_metrics,
            )
            history.append(record)

            logger.info(
                "epoch %d done: train_loss=%.4f train_f1=%.4f train_p=%.4f train_r=%.4f "
                "| val_loss=%.4f val_f1=%.4f val_p=%.4f val_r=%.4f",
                epoch, train_loss,
                train_metrics["f1"], train_metrics["precision"], train_metrics["recall"],
                val_loss,
                val_metrics["f1"], val_metrics["precision"], val_metrics["recall"],
            )

            # last checkpoint（每轮覆盖，推理布局保持兼容）
            save_checkpoint(
                last_dir, model, tokenizer, training_config,
                metrics={"epoch": epoch, "train_loss": train_loss,
                         "train_metrics": train_metrics,
                         "val_loss": val_loss, **val_metrics},
            )

            # best checkpoint（按 Validation F1，逻辑保持不变）
            if val_metrics["f1"] > best_f1:
                best_f1 = val_metrics["f1"]
                save_checkpoint(
                    best_dir, model, tokenizer, training_config,
                    metrics={"epoch": epoch, "train_loss": train_loss,
                             "train_metrics": train_metrics,
                             "val_loss": val_loss, **val_metrics},
                )
                logger.info("new best model saved: val_f1=%.4f (epoch=%d)", best_f1, epoch)
                _save_resume(RESUME_BEST_NAME, epoch, 0, best=True)

            # 训练级 checkpoint_last（每轮）
            if run_dir is not None and save_every_epoch > 0:
                _save_resume(RESUME_LAST_NAME, epoch, 0)

            # Early stopping（可选开启，patience 入配置；不影响 best 保存）
            if early_stopper is not None and early_stopper.step(val_metrics["f1"]):
                logger.info(
                    "early stopping triggered at epoch=%d (patience=%d, best_val_f1=%.4f)",
                    epoch, early_stopper.patience, early_stopper.best_f1,
                )
                break
    except KeyboardInterrupt:
        # Ctrl+C：尽力保存中断点（含 epoch 内 step 进度）后原样抛出，
        # 保证可从 checkpoint_interrupt.pt 恢复
        logger.warning(
            "KeyboardInterrupt caught — saving interrupt checkpoint "
            "(epoch=%s step=%s)", cur_epoch, cur_step,
        )
        _save_resume(RESUME_INTERRUPT_NAME, cur_epoch, cur_step)
        raise

    logger.info("training finished. best_val_f1=%.4f", best_f1)
    return history
