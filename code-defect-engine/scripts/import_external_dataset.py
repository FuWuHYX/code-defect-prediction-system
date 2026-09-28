"""公开缺陷数据集导入入口（默认 dry-run，--apply 才写库）。

用法：
    python scripts/import_external_dataset.py data/external/promise_xxx.json
    python scripts/import_external_dataset.py data/external/xxx.json --apply

注意：
    - 外部样本写入独立表 external_dataset_sample（自动建表，幂等）；
    - 绝不写 commit_info / defect_label，绝不覆盖现有标签；
    - 非 commit-level JIT 数据只入库留档，不强行与当前模型拼接；
    - 报告：results/external_dataset_import_report.json。
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_args():
    p = argparse.ArgumentParser(description="Import external defect dataset")
    p.add_argument("dataset_json", help="外部数据集 JSON 文件路径")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="apply", action="store_false",
                      default=False, help="只校验与生成报告，不写库（默认）")
    mode.add_argument("--apply", dest="apply", action="store_true",
                      help="显式确认后写入 external_dataset_sample")
    return p.parse_args()


def main():
    args = parse_args()
    path = Path(args.dataset_json)
    if not path.exists():
        print(f"[ERROR] 文件不存在：{path}")
        sys.exit(2)

    from app.data_collection.external_dataset import (
        apply_plan,
        build_import_plan,
        ensure_table,
        write_report,
    )
    from app.data_collection.collector import connect_db_write

    with open(path, "r", encoding="utf-8") as fh:
        try:
            payload = json.load(fh)
        except ValueError as e:
            print(f"[ERROR] JSON 解析失败：{e}")
            sys.exit(2)

    try:
        plan = build_import_plan(payload)
    except ValueError as e:
        print(f"[ERROR] 数据集非法：{e}")
        sys.exit(2)

    mode = "apply" if args.apply else "dry-run"
    s = plan.summary()
    print("=" * 64)
    print(f"External Dataset Import - {mode.upper()}")
    print("=" * 64)
    print(f"dataset_name   : {s['dataset_name']}")
    print(f"source_version : {s['source_version']}")
    print(f"total          : {s['total']}")
    print(f"valid          : {s['valid']}")
    print(f"invalid        : {s['invalid']}")
    print(f"with_features  : {s['with_features']}")
    print(f"with_text      : {s['with_text']}")
    print(f"duplicate      : {s['duplicate_in_file']}")
    print(f"to_insert      : {s['to_insert']}")

    if not args.apply:
        write_report(plan, mode="dry-run", inserted=0)
        print("\n[DRY-RUN] 未写库。确认后追加 --apply。")
        return

    conn = connect_db_write()
    try:
        ensure_table(conn)
        inserted = apply_plan(conn, plan)
    finally:
        conn.close()
    write_report(plan, mode="apply", inserted=inserted)
    print(f"\n[APPLY] 实际插入 {inserted} 条（重复 sample_id 自动跳过）。")
    print("[提示] 外部样本独立存放；是否并入训练宇宙由 Dataset Builder 显式决定。")


if __name__ == "__main__":
    main()
