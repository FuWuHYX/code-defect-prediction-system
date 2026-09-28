"""对单个 commit 执行缺陷预测（读 DB 的 commit_message + diff，本地 Git 兜底）。

用法：
    python scripts/predict_commit.py --commit-id 123
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    parser = argparse.ArgumentParser(description="Predict defect risk for one commit")
    parser.add_argument("--commit-id", type=int, required=True, help="commit_info.id")
    args = parser.parse_args()

    from app.finetune.finetune_config import BEST_CKPT_DIR
    from app.finetune.predictor import DefectPredictor

    if not (BEST_CKPT_DIR / "model.pt").exists():
        print(f"[ERROR] 未找到训练好的模型：{BEST_CKPT_DIR / 'model.pt'}")
        print("        请先在 CUDA 环境完成训练（train_codebert.py）。")
        sys.exit(2)

    predictor = DefectPredictor(BEST_CKPT_DIR)
    pred = predictor.predict_commit_id(args.commit_id)

    label_text = "DEFECT" if pred.predicted_label == 1 else "NORMAL"
    print("\n" + "=" * 60)
    print("Single Commit Prediction")
    print("=" * 60)
    print(f"Commit ID             : {pred.commit_id}")
    print(f"Prediction            : {label_text} ({pred.predicted_label})")
    print(f"Defect Probability    : {pred.defect_probability:.4f}")
    print(f"Normal Probability    : {pred.normal_probability:.4f}")
    print(f"Risk Level            : {pred.risk}")
    print(f"Diff Source           : {pred.diff_source}")
    print(f"Input Text Chars      : {pred.text_chars}"
          f"{' [truncated]' if pred.truncated else ''}")


if __name__ == "__main__":
    main()
