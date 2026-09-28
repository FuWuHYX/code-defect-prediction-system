"""CodeBERT Semantic Baseline 主实验（Frozen CLS 768 + StandardScaler + LR）。

固定 seed=42，与 Fine-tuning 使用完全相同的样本 / 文本 / train-val-test ID。
会写入一个新版本模型（models/codebert-semantic-lr_vN.joblib）和一行 model_info，
不覆盖任何既有模型。

用法：
    python scripts/train_semantic_baseline.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    from app.finetune.data_source import connect_db
    from app.finetune.finetune_config import SMALL_DATASET_THRESHOLD
    from app.finetune.semantic_baseline import run_semantic_experiment
    from app.finetune.split_manifest import build_manifest

    print("=" * 60)
    print("CodeBERT Semantic Baseline (frozen CLS + LogisticRegression)")
    print("=" * 60)

    # 1) 统一 split manifest（与 XGBoost TIME_BASED 的差异一并固化输出）
    manifest = build_manifest(write=True)
    ids = manifest["comparison_with_xgboost_time_based"]
    ov = ids["test_set_overlap"]
    print(f"split manifest        : results/experiment_split.json")
    print(f"  codebert            : 70/15/15 stratified seed=42 "
          f"(test={ov['codebert_test_size']})")
    print(f"  xgboost formal      : TIME_BASED 80/20 "
          f"(test={ov['xgboost_test_size']}, overlap={ov['intersection']}, "
          f"jaccard={ov['jaccard']})")

    # 2) 训练（GPU 提取冻结向量，64 样本很快；缓存命中后近乎瞬时）
    result = run_semantic_experiment(seed=42)
    m = result.metrics
    cm = m["confusion_matrix"]

    print("\n" + "=" * 60)
    print("Test Set Metrics (CodeBERT Semantic LR)")
    print("=" * 60)
    print(f"Accuracy              : {m['accuracy']:.4f}")
    print(f"Precision             : {m['precision']:.4f}")
    print(f"Recall                : {m['recall']:.4f}")
    print(f"F1                    : {m['f1']:.4f}")
    print(f"ROC-AUC               : {m['roc_auc']:.4f}")
    print(f"PR-AUC                : {m['pr_auc']:.4f}")
    print("Confusion Matrix      :")
    print(f"                    pred normal  pred defect")
    print(f"  true normal          {cm['tn']:>6d}        {cm['fp']:>6d}")
    print(f"  true defect          {cm['fn']:>6d}        {cm['tp']:>6d}")
    print(f"\ncache                 : {result.cache_stats}")
    print(f"model saved           : {result.model_path}")
    print("artifacts             : results/codebert_semantic_experiment.json/.csv")
    print("                        results/codebert_model_comparison.json")

    train_n = len(result.groups["train"])
    if train_n < SMALL_DATASET_THRESHOLD:
        print("\n[WARNING] Dataset size is too small for statistically reliable "
              "deep-learning evaluation.")


if __name__ == "__main__":
    main()
