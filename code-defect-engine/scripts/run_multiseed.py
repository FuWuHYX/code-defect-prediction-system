"""CodeBERT Semantic Baseline 多 seed 稳定性实验（42/52/62/72/82）。

仅做稳定性分析：不保存生产模型、不写 model_info。
用法：
    python scripts/run_multiseed.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    from app.finetune.multiseed import run_multiseed

    result = run_multiseed()
    print("=" * 60)
    print("Multi-seed Stability (CodeBERT Semantic LR)")
    print("=" * 60)
    print(f"{'seed':>6} {'P':>8} {'R':>8} {'F1':>8} {'ROC-AUC':>9} {'PR-AUC':>9}")
    for row in result["per_seed"]:
        print(f"{row['seed']:>6} {row['precision']:>8.4f} {row['recall']:>8.4f} "
              f"{row['f1']:>8.4f} {row['roc_auc']:>9.4f} {row['pr_auc']:>9.4f}")
    print("-" * 60)
    for key in ("f1", "roc_auc", "pr_auc"):
        s = result["summary"][key]
        print(f"{key:>8}: mean={s['mean']:.4f}  std={s['std']:.4f}")
    print("\nartifacts: results/codebert_semantic_multiseed.json / .csv")


if __name__ == "__main__":
    main()
