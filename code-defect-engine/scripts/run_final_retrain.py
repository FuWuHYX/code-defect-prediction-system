"""扩充标签后的统一重训练 + Final Fusion 前置准备（端到端编排）。

流程：
    1. 重新审计标签（results/final_label_audit.{json,csv}）；
    2. 构建统一样本宇宙（defect_label IS NOT NULL，JIT+文本齐全）；
    3. 固化 70/15/15 stratified split（seed=42）：
       results/final_experiment_split.json + data/finetune/commit_dataset_final.json；
    4. 同一 split 重训 XGBoost-Code/History/Fusion（新版本 v4，不覆盖）；
    5. CodeBERT Fine-tuning 重训（本地离线 GPU，AMP/AdamW/warmup/
       class weight/early stopping/best by Val F1，新 checkpoint 目录）；
    6. CodeBERT Semantic LR 重训（新版本 v2，embedding 缓存复用）；
    7. results/retrained_model_comparison.{json,csv}（五模型同 test，客观对比）；
    8. data/fusion/fusion_dataset.npz（783 维）+ results/fusion_dataset_report.json。

本脚本不训练 Final Fusion Classifier，不做 SHAP/LLM/prediction_result/
Dashboard/在线接口/自动调参，不写任何 defect_label。

用法：
    .venv\\Scripts\\python.exe -X utf8 scripts/run_final_retrain.py
    .venv\\Scripts\\python.exe -X utf8 scripts/run_final_retrain.py --skip-finetune
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_args():
    p = argparse.ArgumentParser(description="Unified final retraining pipeline")
    p.add_argument(
        "--skip-finetune", action="store_true",
        help="跳过 CodeBERT 全量微调（仅应急调试；正式实验不得跳过）",
    )
    return p.parse_args()


def main():
    args = parse_args()

    from app.finetune.data_source import connect_db
    from app.retrain import retrain_codebert, retrain_xgboost
    from app.retrain.comparison import build_comparison
    from app.retrain.final_split import (
        group_by_manifest,
        make_unified_split,
        save_final_split,
        write_final_dataset_json,
    )
    from app.retrain.fusion_dataset import build_fusion_dataset
    from app.retrain.unified_data import load_unified_samples

    print("=" * 70)
    print("Unified Retraining + Final Fusion Data Preparation")
    print("=" * 70)

    conn = connect_db()
    try:
        # 1) 审计 + 2) 统一样本宇宙
        unified, build_report, audit = load_unified_samples(conn)
        o = audit["overall"]
        print(
            f"[1/8] label audit: total={o['total_rows']} "
            f"label0={o['defect_label_0']} label1={o['defect_label_1']} "
            f"NULL={o['defect_label_null']}"
        )
        print(
            f"      unified universe: valid={build_report.valid_samples} "
            f"(normal={build_report.negative}, defect={build_report.positive}) "
            f"filtered={build_report.as_dict()['filtered_count']}"
        )

        # 3) 固化 split + 统一文本数据集
        split = make_unified_split(unified)
        write_final_dataset_json(unified, build_report)
        manifest = save_final_split(unified, split)
        groups, manifest = group_by_manifest(unified)
        dist = manifest["label_distribution"]
        print(
            f"[2/8] fixed split {manifest['strategy']} seed={manifest['random_seed']}: "
            f"train={dist['train']} val={dist['val']} test={dist['test']}"
        )
        print("      results/final_experiment_split.json")

        # 4) XGBoost ×3
        xgb_records = retrain_xgboost.run_all_xgboost(groups, conn=conn)
        for r in xgb_records:
            print(
                f"[3/8] {r.display_name} {r.version}: "
                f"f1={r.metrics['f1']:.4f} roc={r.metrics['roc_auc']:.4f} "
                f"pr={r.metrics['pr_auc']:.4f}"
            )

        # 5) CodeBERT Fine-tuning（GPU 强制）
        if args.skip_finetune:
            print("\n[4/8][SKIP] CodeBERT Fine-tuning (--skip-finetune)")
            from app.retrain.retrain_config import FINAL_FT_TEST_METRICS_JSON
            import json
            with open(FINAL_FT_TEST_METRICS_JSON, "r", encoding="utf-8") as fh:
                ft_metrics = json.load(fh)
            finetune_result = {
                "model_name": "CodeBERT Fine-tuning",
                "model_code": "CODEBERT_FINETUNE",
                "version": "reused",
                "train_count": len(groups["train"]),
                "val_count": len(groups["val"]),
                "test_count": len(groups["test"]),
                "best_epoch": None,
                "metrics": ft_metrics,
                "best_checkpoint_dir": "checkpoints/codebert_defect_final_best",
            }
        else:
            print("\n[4/8] CodeBERT Fine-tuning (offline local model, CUDA required) ...")
            finetune_result = retrain_codebert.run_finetune_retrain(groups, conn=conn)
            print(
                f"      best_epoch={finetune_result['best_epoch']} "
                f"test f1={finetune_result['metrics']['f1']:.4f} "
                f"roc={finetune_result['metrics']['roc_auc']:.4f} "
                f"pr={finetune_result['metrics']['pr_auc']:.4f}"
            )

        # 6) Semantic LR（embedding 缓存优先）
        print("\n[5/8] CodeBERT Semantic LogisticRegression ...")
        semantic_result = retrain_codebert.run_semantic_lr_retrain(conn=conn)
        m = semantic_result["metrics"]
        print(
            f"      {semantic_result['version']}: "
            f"f1={m['f1']:.4f} roc={m['roc_auc']:.4f} pr={m['pr_auc']:.4f}"
        )

        # 7) 五模型统一对比
        print("\n[6/8] unified model comparison ...")
        comparison = build_comparison(
            xgb_records=xgb_records,
            semantic_result=semantic_result,
            finetune_result=finetune_result,
            manifest=manifest,
        )
        print("      results/retrained_model_comparison.json / .csv")

        # 8) 783 维 fusion 数据集
        print("\n[7/8] building 783-dim fusion dataset (15 JIT + 768 embedding) ...")
        fusion_report = build_fusion_dataset(
            unified, build_report=build_report
        )
        d = fusion_report["dimensions"]
        print(
            f"      n={fusion_report['total_samples']} "
            f"jit={d['jit_dim']} emb={d['embedding_dim']} total={d['total_dim']} "
            f"(is_783={d['total_dim_is_783']})"
        )
        print("      data/fusion/fusion_dataset.npz")
        print("      results/fusion_dataset_report.json")

        print("\n[8/8] DONE. Final Fusion Classifier was NOT trained (by design).")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
