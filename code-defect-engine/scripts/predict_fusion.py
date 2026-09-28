"""Final Fusion 离线推理：对单个 commit 输出概率与风险等级（只读，不写库）。

用法：
    python scripts/predict_fusion.py --commit-id 62
    python scripts/predict_fusion.py --commit-id 62 --model xgboost
    python scripts/predict_fusion.py --commit-id 62 --model both
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _print_prediction(pred) -> None:
    label_text = "DEFECT" if pred.prediction_label == 1 else "NORMAL"
    print("\n" + "-" * 60)
    print(f"Model                 : {pred.model_name} {pred.model_version}")
    print(f"Commit ID             : {pred.commit_id}")
    print(f"Prediction            : {label_text} ({pred.prediction_label})")
    print(f"Defect Probability    : {pred.defect_probability:.4f}")
    print(f"Normal Probability    : {pred.normal_probability:.4f}")
    print(f"Risk Level            : {pred.risk_level}")
    print(
        f"Features              : JIT({pred.jit_dim}) + "
        f"CodeBERT({pred.embedding_dim}) = {pred.fusion_dim}"
    )
    print(
        f"Diff Source           : {pred.diff_source} | "
        f"text_chars={pred.text_chars} | "
        f"embedding_cache_hit={pred.embedding_cache_hit}"
    )


def main():
    parser = argparse.ArgumentParser(description="Final Fusion offline prediction")
    parser.add_argument("--commit-id", type=int, required=True, help="commit_info.id")
    parser.add_argument(
        "--model", choices=("lr", "xgboost", "both"), default="lr",
        help="选择融合模型（默认 lr）",
    )
    args = parser.parse_args()

    from app.fusion.fusion_predictor import FusionPredictor

    kinds = ("lr", "xgboost") if args.model == "both" else (args.model,)
    for kind in kinds:
        predictor = FusionPredictor(kind)
        try:
            pred = predictor.predict_commit_id(args.commit_id)
        except Exception as e:  # noqa: BLE001 - CLI 直接面向用户输出
            print(f"[ERROR] {kind} 推理失败：{type(e).__name__}: {e}")
            sys.exit(2)
        _print_prediction(pred)


if __name__ == "__main__":
    main()
