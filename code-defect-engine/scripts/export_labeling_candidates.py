"""导出待标注候选样本（只读，不改任何 defect_label，不生成伪标签）。

输出 outputs/labeling_candidates.csv：
defect_label IS NULL 的 commit，含基础元信息与文件/diff 摘要，
供后续人工标注或 SZZ 使用。MANUAL / DATASET 真实标签绝不入候选集。

用法：
    python scripts/export_labeling_candidates.py [--limit N]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    parser = argparse.ArgumentParser(description="Export unlabeled commit candidates")
    parser.add_argument("--limit", type=int, default=None, help="最多导出条数")
    args = parser.parse_args()

    from app.finetune.data_source import connect_db
    from app.finetune.label_tools import export_labeling_candidates

    conn = connect_db()
    try:
        result = export_labeling_candidates(conn, limit=args.limit, persist=True)
    finally:
        conn.close()

    print("=" * 60)
    print("Labeling Candidates Export (read-only, no labels modified)")
    print("=" * 60)
    print(f"exported rows         : {result['rows']}")
    print(f"output                : {result['path']}")


if __name__ == "__main__":
    main()
