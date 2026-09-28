"""在 held-out 测试集上评估 best checkpoint（15%，训练全程未参与）。

产物：
    outputs/codebert_test_metrics.json  Accuracy/Precision/Recall/F1/ROC-AUC/PR-AUC/混淆矩阵
    outputs/codebert_predictions.csv    commit_id,true_label,predicted_label,defect_probability

用法：
    python scripts/evaluate_codebert.py
"""

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    import torch
    import torch.nn as nn

    from app.finetune.data_source import load_dataset_json
    from app.finetune.finetune_config import (
        BEST_CKPT_DIR,
        PREDICTIONS_CSV,
        SPLIT_JSON,
        TEST_METRICS_JSON,
    )
    from app.finetune.metrics import compute_classification_metrics
    from app.finetune.predictor import DefectPredictor
    from app.finetune.splitting import stratified_split
    from app.finetune.torch_dataset import CommitTorchDataset, make_loader
    from app.finetune.trainer import evaluate_model

    # 1) 取与训练一致的 test 划分（优先 splits.json，缺失则同 seed 重算）
    all_samples = [s for s in load_dataset_json() if s.text.strip()]
    test_ids = None
    if SPLIT_JSON.exists():
        with open(SPLIT_JSON, "r", encoding="utf-8") as fh:
            test_ids = set(json.load(fh).get("test", []))
    if test_ids is not None:
        test_samples = [s for s in all_samples if s.commit_id in test_ids]
    else:
        test_samples = stratified_split(all_samples).test
    if not test_samples:
        print("[ERROR] 测试集为空，请先 prepare_dataset / train。")
        sys.exit(2)

    # 2) 加载 best checkpoint
    predictor = DefectPredictor(BEST_CKPT_DIR)
    model, tokenizer = predictor.model, predictor.tokenizer
    device = predictor.device
    print(f"checkpoint            : {BEST_CKPT_DIR} ({device})")
    print(f"test samples          : {len(test_samples)}")

    loader = make_loader(
        CommitTorchDataset(test_samples, tokenizer, predictor.max_length),
        batch_size=8, shuffle=False,
    )

    # 3) 推理 + 指标（评估使用无类别权重的标准 CE 计算 loss，仅作参考）
    criterion = nn.CrossEntropyLoss()
    _, y_true, y_pred, probs = evaluate_model(
        model, loader, criterion, device,
        use_amp=(device.type == "cuda"),
    )
    metrics = compute_classification_metrics(y_true, y_pred, probs)

    # 4) 落盘
    OUTPUT_DIR = TEST_METRICS_JSON.parent
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(TEST_METRICS_JSON, "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, ensure_ascii=False, indent=2)

    with open(PREDICTIONS_CSV, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["commit_id", "true_label", "predicted_label", "defect_probability"]
        )
        for s, yp, p in zip(test_samples, y_pred, probs):
            writer.writerow([s.commit_id, s.label, yp, f"{p:.6f}"])

    # 5) 控制台汇报
    cm = metrics["confusion_matrix"]
    print("\n" + "=" * 60)
    print("Test Set Metrics (best checkpoint)")
    print("=" * 60)
    print(f"Accuracy              : {metrics['accuracy']:.4f}")
    print(f"Precision (defect)    : {metrics['precision']:.4f}")
    print(f"Recall (defect)       : {metrics['recall']:.4f}")
    print(f"F1 (defect)           : {metrics['f1']:.4f}")
    roc = metrics["roc_auc"]
    prauc = metrics["pr_auc"]
    print(f"ROC-AUC               : {f'{roc:.4f}' if roc is not None else 'N/A (single class)'}")
    print(f"PR-AUC                : {f'{prauc:.4f}' if prauc is not None else 'N/A (single class)'}")
    print("Confusion Matrix      :")
    print(f"                    pred normal  pred defect")
    print(f"  true normal          {cm['tn']:>6d}        {cm['fp']:>6d}")
    print(f"  true defect          {cm['fn']:>6d}        {cm['tp']:>6d}")
    print(f"\nmetrics json          : {TEST_METRICS_JSON}")
    print(f"predictions csv       : {PREDICTIONS_CSV}")


if __name__ == "__main__":
    main()
