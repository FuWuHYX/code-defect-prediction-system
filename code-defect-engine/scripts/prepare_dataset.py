"""构建 CodeBERT 微调数据集（只读 MySQL + 本地 Git 兜底，CPU 可运行）。

产物：
    data/finetune/commit_dataset.json  全量样本（text/label/来源/截断标记）
    data/finetune/splits.json          70/15/15 分层划分的 commit_id

用法：
    python scripts/prepare_dataset.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    from app.finetune.data_source import DATASET_JSON, collect_dataset
    from app.finetune.splitting import (
        format_split_report,
        save_split,
        stratified_split,
    )

    print("=" * 60)
    print("Prepare CodeBERT Fine-tuning Dataset (read-only)")
    print("=" * 60)

    samples, report = collect_dataset(write=True)

    print(f"\ntotal labeled commits : {report.total_labeled}")
    print(f"  positive (defect)   : {report.positive}")
    print(f"  negative (normal)   : {report.negative}")
    print(f"diff from database    : {report.source_db}")
    print(f"diff from local git   : {report.source_git}")
    print(f"diff unavailable      : {report.source_none}")
    print(f"empty text (skipped)  : {report.empty_text}")
    print(f"truncated samples     : {report.truncated}")
    print(f"projects              : {report.projects}")
    print(f"dataset written       : {DATASET_JSON}")

    if report.failures:
        print(f"\n[WARN] {len(report.failures)} commit(s) failed to build diff:")
        for msg in report.failures[:20]:
            print("   -", msg)

    # 仅对有文本的样本做分层划分
    usable = [s for s in samples if s.text.strip()]
    print(f"\nusable for split      : {len(usable)} / {len(samples)}")
    result = stratified_split(usable)
    save_split(result)
    print()
    print(format_split_report(result))

    if not usable:
        print("\n[ERROR] no usable textual sample; check database / local git repo.")
        sys.exit(2)

    print("\n[OK] dataset ready. Next: smoke train then full train (GPU required).")


if __name__ == "__main__":
    main()
