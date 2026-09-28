"""数据集版本构建入口（新大数据集专用，旧 64 条固定实验不受影响）。

用法：
    # 分层随机（默认）
    python scripts/build_dataset.py

    # 时间序划分（旧→train，新→test，防时间泄漏）
    python scripts/build_dataset.py --strategy time-based

    # 项目级 holdout（跨项目泛化）
    python scripts/build_dataset.py --strategy project-holdout \
        --holdout-projects spring-cloud-gateway

    # 显式版本（目录已存在会拒绝）
    python scripts/build_dataset.py --version dataset_v002

产出：data/datasets/dataset_vXXX/{manifest,samples.json,labels.csv,split,statistics}.json
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

STRATEGY_ALIASES = {
    "stratified-random": "STRATIFIED_RANDOM",
    "stratified": "STRATIFIED_RANDOM",
    "time-based": "TIME_BASED",
    "time": "TIME_BASED",
    "project-holdout": "PROJECT_HOLDOUT",
    "holdout": "PROJECT_HOLDOUT",
}


def parse_args():
    p = argparse.ArgumentParser(description="Build versioned dataset (vXXX)")
    p.add_argument("--strategy", default="stratified-random",
                   choices=sorted(STRATEGY_ALIASES.keys()))
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--val-ratio", type=float, default=0.15)
    p.add_argument("--test-ratio", type=float, default=0.15)
    p.add_argument("--holdout-projects", nargs="*", default=None,
                   help="PROJECT_HOLDOUT 的测试项目 key 列表")
    p.add_argument("--version", default=None,
                   help="显式数据集版本（dataset_v002）；默认自动递增")
    return p.parse_args()


def main():
    args = parse_args()

    from app.dataset_versioning.builder import (
        DATASETS_ROOT,
        DatasetVersionError,
        build_dataset,
        load_samples_from_db,
    )
    from app.dataset_versioning.splits import SplitError

    strategy = STRATEGY_ALIASES[args.strategy]
    if strategy == "PROJECT_HOLDOUT" and not args.holdout_projects:
        print("[ERROR] PROJECT_HOLDOUT 需要 --holdout-projects key1 key2 ...")
        sys.exit(2)

    print("=" * 64)
    print("Build Versioned Dataset")
    print("=" * 64)
    print(f"strategy={strategy} seed={args.seed} "
          f"val={args.val_ratio} test={args.test_ratio}")

    try:
        samples, db_report = load_samples_from_db()
    except Exception as e:  # noqa: BLE001
        print(f"[ERROR] 样本宇宙构建失败：{e}")
        print("提示：统一样本宇宙要求已标注 commit 同时具备 15 维 JIT 特征与非空文本。")
        sys.exit(2)

    print(f"samples from DB: {len(samples)} "
          f"(positive={sum(1 for s in samples if s.label == 1)})")
    if len(samples) < 30:
        print("[WARN] 样本量过小，建议先运行 collect_projects.py 扩充数据")

    try:
        result = build_dataset(
            samples,
            strategy=strategy,
            seed=args.seed,
            val_ratio=args.val_ratio,
            test_ratio=args.test_ratio,
            holdout_projects=args.holdout_projects,
            dataset_version=args.version,
            datasets_root=DATASETS_ROOT,
        )
    except (DatasetVersionError, SplitError) as e:
        print(f"[ERROR] {e}")
        sys.exit(2)

    manifest = result["manifest"]
    stats = result["statistics"]
    print("-" * 64)
    print(f"dataset_version : {manifest['dataset_version']}")
    print(f"target          : {result['target']}")
    print(f"samples         : {stats['total_samples']} "
          f"(dup_excluded={stats['duplicate_excluded']}, "
          f"usable={stats['usable_for_split']})")
    print(f"labels          : pos={stats['label_distribution']['positive']} "
          f"neg={stats['label_distribution']['negative']}")
    print(f"projects        : {manifest['projects']}")
    print("split:")
    for name, c in stats["split"].items():
        print(f"  {name:5s}: total={c['total']} pos={c['positive']} neg={c['negative']}")
    print("\n[OK] 数据集已版本化。旧实验（data/finetune + 64 条）不受影响。")
    print("下一步示例：")
    print(f"  python scripts/train.py --mode full "
          f"--dataset-version {manifest['dataset_version']} "
          f"--model codebert-finetune")
    _ = json  # 保持 json 导入一致性（manifest 已由 builder 落盘）


if __name__ == "__main__":
    main()
