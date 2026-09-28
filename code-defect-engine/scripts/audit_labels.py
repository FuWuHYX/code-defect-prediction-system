"""标签状态审计（只读 MySQL）。

输出 results/label_audit.json / .csv：
Commit 总数、defect_label 0/1/NULL、label_source 分布。

用法：
    python scripts/audit_labels.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    from app.finetune.data_source import connect_db
    from app.finetune.label_tools import audit_labels

    conn = connect_db()
    try:
        report = audit_labels(conn, persist=True)
    finally:
        conn.close()

    o = report["overall"]
    b = report["active_breakdown"]
    print("=" * 60)
    print("Label Audit (read-only)")
    print("=" * 60)
    print(f"total rows            : {o['total_rows']} "
          f"(active={o['is_deleted_0']}, deleted={o['is_deleted_1']})")
    print(f"defect_label = 0      : {b['normal_label_0']}")
    print(f"defect_label = 1      : {b['defect_label_1']}")
    print(f"defect_label IS NULL  : {b['unlabeled_null']}")
    print("\nby label_source (active):")
    print(f"{'source':>12} {'total':>6} {'label=0':>8} {'label=1':>8} {'NULL':>6}")
    for src, v in sorted(report["by_label_source"].items()):
        print(f"{src:>12} {v['total']:>6} {v['label_0']:>8} "
              f"{v['label_1']:>8} {v['label_null']:>6}")
    print("\nartifacts: results/label_audit.json / .csv")


if __name__ == "__main__":
    main()
