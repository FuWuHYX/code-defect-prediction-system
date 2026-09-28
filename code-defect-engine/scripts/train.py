"""统一训练入口（full / resume / incremental 三种模式）。

内部一律通过 subprocess 调用【现有脚本 / trainer】，不重复实现训练逻辑，
也绝不删除或修改旧脚本。每次启动都会在 results/training_tasks/ 落盘
任务状态（RUNNING → SUCCESS/FAILED/PAUSED），供只读 API 查询：
    GET /api/engine/training/tasks

用法：
    # 1) 全量重训（实验分层 B：新 Dataset v2 命名空间，不触碰旧 64 条产物）
    python scripts/train.py --mode full --model xgboost
    python scripts/train.py --mode full --model codebert-finetune \
        --dataset-version dataset_v002

    # 2) 断点续训（同一轮训练中断恢复）
    python scripts/train.py --mode resume \
        --checkpoint checkpoints/codebert_dataset_v002/checkpoint_last.pt

    # 3) 增量训练
    python scripts/train.py --mode incremental --family xgboost-fusion \
        --base-model models/xgboost-fusion_v3.json \
        --base-dataset dataset_v001 --dataset-version dataset_v002

实验分层约定（论文可追溯性）：
    A. 原始小样本实验（64 条，STRATIFIED_70_15_15 seed=42）：
       旧产物 results/retrained_* / baseline_experiment.json /
       checkpoints/codebert_defect_* 只读保留，任何命令都不会覆盖；
    B. 扩展数据集实验（Dataset v2+）：全部落在新命名空间
       data/datasets/dataset_vXXX、checkpoints/<run_id>/、
       results/incremental/、results/training_tasks/。
    每次训练的可追溯信息：dataset manifest（data/datasets/<v>/manifest.json）
    + checkpoint 内 config/history/dataset_version/split_version
    + 训练任务 JSON（command / seed / 起止时间 / 状态）。
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SCRIPTS_DIR = Path(__file__).resolve().parent


def parse_args():
    p = argparse.ArgumentParser(description="Unified training entry")
    p.add_argument("--mode", required=True,
                   choices=["full", "resume", "incremental"])
    # full
    p.add_argument("--model", default=None,
                   choices=["xgboost", "codebert-finetune"],
                   help="full 模式：xgboost=三组统一重训；codebert-finetune=微调")
    p.add_argument("--dataset-version", default=None,
                   help="codebert-finetune：data/datasets/<V> 固化 split")
    # resume
    p.add_argument("--checkpoint", default=None,
                   help="resume 模式：训练级 checkpoint（checkpoint_last.pt 等）")
    # incremental
    p.add_argument("--family", default=None,
                   help="incremental 模式：xgboost-code|history|fusion|semantic-sgd|fusion-sgd")
    p.add_argument("--base-model", default=None)
    p.add_argument("--base-dataset", default=None)
    p.add_argument("--replay-ratio", type=float, default=None)
    p.add_argument("--epochs", type=int, default=None,
                   help="codebert 训练轮数 / SGD partial_fit 轮数")
    p.add_argument("--lr", type=float, default=None)
    p.add_argument("--batch-size", type=int, default=None)
    p.add_argument("--run-id", default=None)
    p.add_argument("--save-every-steps", type=int, default=None)
    p.add_argument("--save-every-epoch", type=int, default=None)
    p.add_argument("--holdout-projects", default=None)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--no-register-db", action="store_true")
    p.add_argument("--dry-run", action="store_true",
                   help="incremental 专有：只预检不训练")
    p.add_argument("--smoke", action="store_true", help="codebert 冒烟")
    p.add_argument("--no-fp16", action="store_true")
    p.add_argument("--early-stopping", action="store_true")
    p.add_argument("--patience", type=int, default=None)
    return p.parse_args()


def _common_flags(args) -> list:
    flags = []
    if args.epochs is not None:
        flags += ["--epochs", str(args.epochs)]
    if args.lr is not None:
        flags += ["--lr", str(args.lr)]
    if args.batch_size is not None:
        flags += ["--batch-size", str(args.batch_size)]
    if args.seed is not None:
        flags += ["--seed", str(args.seed)]
    if args.no_register_db:
        flags.append("--no-register-db")
    if args.no_fp16:
        flags.append("--no-fp16")
    if args.early_stopping:
        flags.append("--early-stopping")
    if args.patience is not None:
        flags += ["--patience", str(args.patience)]
    return flags


def build_command(args) -> tuple:
    """返回 (script_path, cmd_list, model_type)。"""
    if args.mode == "full":
        if args.model == "xgboost":
            # run_final_retrain.py 既有 CLI 只有 --skip-finetune；
            # 正式实验固定注册 model_info，本入口不额外透传参数
            return (SCRIPTS_DIR / "run_final_retrain.py",
                    [str(SCRIPTS_DIR / "run_final_retrain.py")],
                    "xgboost_full")
        if args.model == "codebert-finetune":
            cmd = [str(SCRIPTS_DIR / "train_codebert.py")]
            if args.dataset_version:
                cmd += ["--dataset-version", args.dataset_version]
            if args.run_id:
                cmd += ["--run-id", args.run_id]
            if args.save_every_steps is not None:
                cmd += ["--save-every-steps", str(args.save_every_steps)]
            if args.save_every_epoch is not None:
                cmd += ["--save-every-epoch", str(args.save_every_epoch)]
            if args.smoke:
                cmd.append("--smoke")
            return (SCRIPTS_DIR / "train_codebert.py",
                    cmd + _common_flags(args), "codebert_finetune")
        raise SystemExit("[ERROR] full 模式需要 --model xgboost|codebert-finetune")

    if args.mode == "resume":
        if not args.checkpoint:
            raise SystemExit("[ERROR] resume 模式需要 --checkpoint <checkpoint_last.pt>")
        cmd = [str(SCRIPTS_DIR / "train_codebert.py"), "--resume", args.checkpoint]
        if args.save_every_steps is not None:
            cmd += ["--save-every-steps", str(args.save_every_steps)]
        if args.save_every_epoch is not None:
            cmd += ["--save-every-epoch", str(args.save_every_epoch)]
        if args.run_id:
            cmd += ["--run-id", args.run_id]
        return SCRIPTS_DIR / "train_codebert.py", cmd + _common_flags(args), "codebert_resume"

    # incremental
    if not (args.family and args.base_model and args.base_dataset
            and args.dataset_version):
        raise SystemExit(
            "[ERROR] incremental 模式需要 --family --base-model --base-dataset "
            "--dataset-version"
        )
    cmd = [
        str(SCRIPTS_DIR / "train_incremental.py"),
        "--family", args.family,
        "--base-model", args.base_model,
        "--base-dataset", args.base_dataset,
        "--dataset-version", args.dataset_version,
    ]
    if args.replay_ratio is not None:
        cmd += ["--replay-ratio", str(args.replay_ratio)]
    if args.epochs is not None:
        cmd += ["--epochs", str(args.epochs)]
    if args.holdout_projects:
        cmd += ["--holdout-projects", args.holdout_projects]
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    if args.no_register_db:
        cmd.append("--no-register-db")
    if args.dry_run:
        cmd.append("--dry-run")
    return SCRIPTS_DIR / "train_incremental.py", cmd, f"incremental_{args.family}"


def main():
    args = parse_args()
    script, cmd, model_type = build_command(args)
    full_cmd = [sys.executable, str(script)] + cmd[1:]
    if model_type in ("codebert_finetune", "codebert_resume"):
        # 与 train_codebert.py 自身一致：-X utf8 防止 Windows GBK 编码问题
        full_cmd.insert(1, "-X")
        full_cmd.insert(2, "utf8")

    from app.training.training_state import (
        STATUS_FAILED,
        STATUS_PAUSED,
        STATUS_SUCCESS,
        create_task,
        update_task,
    )

    task = create_task(
        model_type,
        mode=args.mode,
        dataset_version=args.dataset_version or args.base_dataset or "",
        checkpoint=args.checkpoint or "",
        command=" ".join(full_cmd),
    )
    print(f"[TASK] {task['task_id']} ({task['status']})")
    print("[CMD] " + " ".join(full_cmd) + "\n")

    exit_code = 0
    try:
        proc = subprocess.run(full_cmd)
        exit_code = proc.returncode
    except KeyboardInterrupt:
        # Ctrl+C：子进程（同一控制台）同时收到中断并已尽力保存
        # checkpoint_interrupt.pt；此处把任务标记为 PAUSED
        update_task(task["task_id"], status=STATUS_PAUSED,
                    error="KeyboardInterrupt (interrupt checkpoint saved if possible)")
        print(f"\n[TASK] {task['task_id']} → PAUSED")
        sys.exit(130)

    if exit_code == 0:
        update_task(task["task_id"], status=STATUS_SUCCESS)
        print(f"\n[TASK] {task['task_id']} → SUCCESS")
    else:
        update_task(
            task["task_id"], status=STATUS_FAILED,
            error=f"subprocess exit code {exit_code}",
        )
        print(f"\n[TASK] {task['task_id']} → FAILED (exit={exit_code})")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
