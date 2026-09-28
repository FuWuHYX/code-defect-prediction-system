"""Final Fusion Classifier 端到端编排（训练两个融合模型 + 七模型对比）。

流程：
    1. 加载并校验 data/fusion/fusion_dataset.npz（15/768/783、NaN/Inf、
       重复 id、label 缺失、split 泄漏；与 final_experiment_split.json
       完全一致，禁止重新划分）；
    2. 训练 Final Fusion-LR（StandardScaler 只 fit train + LR 固定超参）；
    3. 训练 Final Fusion-XGBoost（复用 baseline XGB 风格 + 类别加权）；
    4. results/final_fusion_experiment.json（样本统计/split/维度/参数/
       指标/路径/运行时间）；
    5. results/final_fusion_comparison.{json,csv}（七模型客观并列）；
    6. model_info 新增两行（model_type=FUSION）。

不做 SHAP / LLM / prediction_result 写库 / Dashboard / 自动调参。

用法：
    .venv\\Scripts\\python.exe -X utf8 scripts/run_final_fusion.py
    .venv\\Scripts\\python.exe -X utf8 scripts/run_final_fusion.py --no-register-db
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_args():
    p = argparse.ArgumentParser(description="Final Fusion Classifier pipeline")
    p.add_argument(
        "--no-register-db", action="store_true",
        help="只保存模型文件，不写 model_info（默认写库）",
    )
    return p.parse_args()


def main():
    args = parse_args()

    from app.finetune.data_source import connect_db
    from app.fusion.fusion_comparison import build_final_fusion_comparison
    from app.fusion.fusion_trainer import run_final_fusion

    print("=" * 70)
    print("Final Fusion Classifier (15 JIT + 768 CodeBERT = 783)")
    print("=" * 70)

    conn = connect_db()
    try:
        out = run_final_fusion(conn=conn, register_db=not args.no_register_db)
        exp = out["experiment"]
        st = exp["sample_statistics"]
        dims = exp["feature_dimensions"]
        print(
            f"[1/3] data: total={st['total']} normal={st['normal']} "
            f"defect={st['defect']} | train={st['train']['total']} "
            f"val={st['val']['total']} test={st['test']['total']}"
        )
        print(
            f"      dims: jit={dims['jit_dim']} emb={dims['codebert_embedding_dim']} "
            f"fusion={dims['fusion_dim']} (is_783={dims['fusion_dim_is_783']})"
        )
        for key, tag in (("lr", "Final Fusion-LR"), ("xgb", "Final Fusion-XGBoost")):
            rec = out[key]
            print(
                f"[{2 if key == 'lr' else 3}/3] {tag} {rec.version}: "
                f"acc={rec.metrics['accuracy']:.4f} f1={rec.metrics['f1']:.4f} "
                f"roc={rec.metrics['roc_auc']:.4f} pr={rec.metrics['pr_auc']:.4f}"
            )
            print(f"      {rec.model_path}")

        build_final_fusion_comparison(out["lr"], out["xgb"])
        print("      results/final_fusion_comparison.json / .csv")
        print("\nDONE. SHAP / LLM / prediction_result 写库均未执行（按设计）。")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
