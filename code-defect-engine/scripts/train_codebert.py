"""CodeBERT 全量微调入口（必须 CUDA GPU）。

用法：
    # 小规模冒烟（少样本、1 epoch，先验证 Dataset/Tokenizer/GPU 前向反向）
    python scripts/train_codebert.py --smoke

    # 正式训练（默认 epochs=3 lr=2e-5 batch=8，沿用旧固定 split 行为）
    python scripts/train_codebert.py

    # 显存不足：batch=4 + 累积 2 步（等效 batch=8），关闭 AMP
    python scripts/train_codebert.py --batch-size 4 --grad-accum 2 --no-fp16

    # 版本化数据集训练（data/datasets/dataset_vXXX，split.json 固化划分）
    python scripts/train_codebert.py --dataset-version dataset_v002

    # 断点续训：同一轮训练中断恢复（optimizer/scheduler/scaler/进度全恢复）
    python scripts/train_codebert.py --resume checkpoints/codebert_v002/checkpoint_last.pt

    # 基于已有模型继续微调（新数据，优化器重置，只载权重，保存新版本）
    python scripts/train_codebert.py --continue-finetune checkpoints/codebert_v001/best \
        --dataset-version dataset_v003

    # 周期 checkpoint（每 100 step / 每 epoch 落一次 checkpoint_last.pt）
    python scripts/train_codebert.py --save-every-steps 100 --save-every-epoch 1

run 目录布局（提供 --dataset-version / --resume / --continue-finetune / --run-id 时启用）：
    checkpoints/<run_id>/
        checkpoint_last.pt / checkpoint_best.pt / checkpoint_interrupt.pt
        best/  last/          （推理布局 model.pt，与旧全局目录互不影响）
未启用 run 目录时保持旧行为（写 codebert_defect_best|last 全局目录）。
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_args():
    p = argparse.ArgumentParser(description="CodeBERT full fine-tuning")
    p.add_argument("--smoke", action="store_true", help="少量样本 1 epoch 冒烟")
    p.add_argument("--epochs", type=int, default=None)
    p.add_argument("--lr", type=float, default=None)
    p.add_argument("--batch-size", type=int, default=None)
    p.add_argument("--grad-accum", type=int, default=None)
    p.add_argument("--weight-decay", type=float, default=None)
    p.add_argument("--warmup-ratio", type=float, default=None)
    p.add_argument("--max-length", type=int, default=None)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--no-fp16", action="store_true", help="关闭 AMP 混合精度")
    p.add_argument("--early-stopping", action="store_true",
                   help="开启 Early Stopping（按 Val F1，patience 默认 2）")
    p.add_argument("--patience", type=int, default=None, help="Early Stopping 容忍轮数")
    # ---- 断点续训 / 增量微调 / 版本化数据集（本阶段新增）----
    p.add_argument("--resume", default=None, metavar="CKPT",
                   help="从训练级 checkpoint 恢复完整状态（同一轮训练中断续跑）")
    p.add_argument("--continue-finetune", default=None, metavar="SRC",
                   help="基于已有模型继续微调（目录 model.pt 或 checkpoint .pt，只载权重）")
    p.add_argument("--dataset-version", default=None, metavar="V",
                   help="使用 data/datasets/<V> 的固化 split（如 dataset_v002）")
    p.add_argument("--run-id", default=None,
                   help="run 目录名（默认 codebert_<dataset_version|时间戳>）")
    p.add_argument("--save-every-steps", type=int, default=0,
                   help="每 N 个优化更新步保存一次 checkpoint_last.pt（0=关闭）")
    p.add_argument("--save-every-epoch", type=int, default=1,
                   help="每 N 个 epoch 保存一次 checkpoint_last.pt（0=关闭）")
    return p.parse_args()


def _smoke_subset(samples, n):
    pos = [s for s in samples if s.label == 1]
    neg = [s for s in samples if s.label == 0]
    half = max(1, n // 2)
    subset = (pos[:half] + neg[: n - half])
    if len(subset) < 2:  # 极端兜底
        subset = samples[:n]
    return subset


def main():
    args_cli = parse_args()

    from app.finetune.finetune_config import CHECKPOINT_DIR, TrainArgs
    from app.finetune.resume import peek_checkpoint_info

    if args_cli.resume and args_cli.continue_finetune:
        print("[ERROR] --resume 与 --continue-finetune 互斥："
              "resume 恢复同一轮训练状态，continue-finetune 基于旧模型开新一轮")
        sys.exit(2)

    args = TrainArgs()
    if args_cli.epochs is not None:
        args.epochs = args_cli.epochs
    if args_cli.lr is not None:
        args.learning_rate = args_cli.lr
    if args_cli.batch_size is not None:
        args.batch_size = args_cli.batch_size
    if args_cli.grad_accum is not None:
        args.grad_accum_steps = args_cli.grad_accum
    if args_cli.weight_decay is not None:
        args.weight_decay = args_cli.weight_decay
    if args_cli.warmup_ratio is not None:
        args.warmup_ratio = args_cli.warmup_ratio
    if args_cli.max_length is not None:
        args.max_length = args_cli.max_length
    if args_cli.seed is not None:
        args.seed = args_cli.seed
    if args_cli.no_fp16:
        args.use_amp = False
    if args_cli.early_stopping:
        args.early_stopping = True
    if args_cli.patience is not None:
        args.patience = args_cli.patience
    if args_cli.smoke:
        args.epochs = 1

    resume_path = Path(args_cli.resume) if args_cli.resume else None
    cf_source = args_cli.continue_finetune
    dataset_version = args_cli.dataset_version or ""

    # ---- resume 预检：checkpoint 携带的 dataset_version 必须与当前一致 ----
    if resume_path is not None:
        try:
            info = peek_checkpoint_info(resume_path)
        except Exception as e:  # noqa: BLE001
            print(f"[ERROR] {e}")
            sys.exit(2)
        ckpt_dv = info["dataset_version"]
        if dataset_version and ckpt_dv and dataset_version != ckpt_dv:
            print(
                f"[ERROR] --dataset-version={dataset_version} 与 checkpoint 的 "
                f"dataset_version={ckpt_dv!r} 不一致，样本可能错位，拒绝 resume"
            )
            sys.exit(2)
        if not dataset_version and ckpt_dv:
            # 自动沿用 checkpoint 的数据集版本，保证恢复后样本完全一致
            dataset_version = ckpt_dv
            print(f"[RESUME] 自动沿用 checkpoint 数据集版本：{ckpt_dv}")
        print(
            "[RESUME CHECK] checkpoint epoch={current_epoch} "
            "global_step={global_step} dataset_version={dataset_version!r}".format(**info)
        )

    # ---- 数据源：版本化数据集 or 旧固定路径 ----
    split_version_label = ""
    if dataset_version:
        from app.finetune.dataset_loader import load_finetune_from_dataset_version

        try:
            train_samples, val_samples, _test, split_meta = (
                load_finetune_from_dataset_version(dataset_version)
            )
        except FileNotFoundError as e:
            print(f"[ERROR] {e}")
            sys.exit(2)
        split_version_label = (
            f"{split_meta['strategy']}(seed={split_meta.get('seed')})"
            if split_meta["strategy"] else dataset_version
        )
        print(
            f"\n[DATASET] {dataset_version} strategy={split_meta['strategy']} "
            f"train={len(train_samples)} val={len(val_samples)} "
            f"(test={len(_test)} 不参与训练)"
        )
    else:
        from app.finetune.data_source import load_dataset_json
        from app.finetune.splitting import (
            format_split_report,
            save_split,
            stratified_split,
        )

        try:
            all_samples = load_dataset_json()
        except FileNotFoundError:
            print("[ERROR] 未找到数据集，请先运行：python scripts/prepare_dataset.py")
            sys.exit(2)

        usable = [s for s in all_samples if s.text.strip()]
        split = stratified_split(usable, seed=args.seed)
        save_split(split)
        print(format_split_report(split))
        train_samples = split.train
        val_samples = split.val
        split_version_label = "STRATIFIED_70_15_15"

    if len(train_samples) < 200:
        print("\n[WARNING] Dataset size is too small for statistically reliable "
              "deep-learning evaluation. "
              f"(train={len(train_samples)} < 200; 仅提示，训练继续)")

    if args_cli.smoke:
        train_samples = _smoke_subset(train_samples, 16)
        val_samples = _smoke_subset(val_samples, 8)
        print(f"\n[SMOKE] train={len(train_samples)} val={len(val_samples)} (1 epoch)")

    # ---- run 目录（resume / continue-finetune / dataset-version / 显式 run-id 启用）----
    run_id = args_cli.run_id
    if run_id is None and (resume_path is not None or cf_source or dataset_version):
        if resume_path is not None:
            run_id = resume_path.parent.name or "codebert_resume"
        elif dataset_version:
            run_id = f"codebert_{dataset_version}"
        else:
            run_id = f"codebert_cf_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    run_dir = None
    best_dir = None
    last_dir = None
    if run_id:
        run_dir = CHECKPOINT_DIR / run_id
        best_dir = run_dir / "best"
        last_dir = run_dir / "last"
        print(f"[RUN] checkpoints dir: {run_dir}")

    print("\n" + "=" * 60)
    print("Build model / tokenizer (offline local CodeBERT)")
    print("=" * 60)
    from app.finetune.model import CodeBertForDefectPrediction
    from app.finetune.torch_dataset import (
        CommitTorchDataset,
        load_tokenizer,
        make_loader,
    )
    from app.finetune.trainer import GpuUnavailableError, train_model

    tokenizer = load_tokenizer()
    model = CodeBertForDefectPrediction(
        num_labels=args.num_labels, dropout=args.dropout
    )
    n_params = sum(p.numel() for p in model.parameters())
    print(f"model parameters      : {n_params:,}")
    print(f"train args            : {args.as_dict()}")

    # ---- continue-finetune：只加载旧模型权重（优化器全新开始）----
    if cf_source:
        from app.finetune.resume import continue_finetune_load

        base_info = continue_finetune_load(model, cf_source, device="cpu")
        print(
            f"[CONTINUE-FINETUNE] base={base_info['base_model']} "
            f"layout={base_info['source_layout']} (optimizer/scheduler 重置)"
        )

    train_loader = make_loader(
        CommitTorchDataset(train_samples, tokenizer, args.max_length),
        batch_size=args.batch_size, shuffle=True,
    )
    val_loader = make_loader(
        CommitTorchDataset(val_samples, tokenizer, args.max_length),
        batch_size=args.batch_size, shuffle=False,
    )

    train_kwargs = {}
    if best_dir is not None:
        train_kwargs["best_dir"] = best_dir
    if last_dir is not None:
        train_kwargs["last_dir"] = last_dir

    try:
        history = train_model(
            model=model,
            tokenizer=tokenizer,
            train_loader=train_loader,
            val_loader=val_loader,
            train_samples=train_samples,
            args=args,
            run_dir=run_dir,
            resume_path=resume_path,
            save_every_steps=args_cli.save_every_steps,
            save_every_epoch=args_cli.save_every_epoch,
            dataset_version=dataset_version,
            split_version=split_version_label,
            **train_kwargs,
        )
    except GpuUnavailableError as e:
        print("\n" + "=" * 60)
        print("TRAINING STOPPED — GPU REQUIRED")
        print("=" * 60)
        print(str(e))
        sys.exit(3)

    print("\n" + "=" * 60)
    print("Training Summary")
    print("=" * 60)
    for rec in history:
        tm, m = rec.train_metrics, rec.val_metrics
        print(
            f"epoch {rec.epoch}: train_loss={rec.train_loss:.4f} "
            f"train_f1={tm.get('f1', 0):.4f} "
            f"val_loss={rec.val_loss:.4f} val_f1={m['f1']:.4f} "
            f"precision={m['precision']:.4f} recall={m['recall']:.4f}"
        )
    best = max(history, key=lambda r: r.val_metrics["f1"])
    print(f"\nbest epoch            : {best.epoch} (val_f1={best.val_metrics['f1']:.4f})")
    if run_dir is not None:
        print(f"checkpoint (best/last): {best_dir} | {last_dir}")
        print(f"resume checkpoints    : {run_dir}/checkpoint_last|best|interrupt.pt")
    else:
        print("checkpoint (best/last): checkpoints/codebert_defect_best|last")
    print("\n[OK] training finished. Next: python scripts/evaluate_codebert.py")


if __name__ == "__main__":
    main()
