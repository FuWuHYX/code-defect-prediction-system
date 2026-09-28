"""SZZ 人工审核结果回写（默认 dry-run，绝不自动写库）。

单文件（向后兼容，行为与旧版一致）：
    python scripts/import_szz_review.py outputs/szz_review.csv --dry-run
    python scripts/import_szz_review.py outputs/szz_review.csv --apply

多项目（支持通配符，推荐用于数据扩充阶段）：
    python scripts/import_szz_review.py "results/szz/*/review_enriched.csv" --dry-run
    python scripts/import_szz_review.py "results/szz/*/review_enriched.csv" --apply
        -> 多文件合并去重（按 inducing_commit_id），审计报告写
           results/label_import_report.{json,csv}

规则（单/多文件一致）：
    只有 review_result=ACCEPT 且 defect_label IS NULL 才写
    defect_label=1, label_source=SZZ；
    MANUAL / DATASET 标签绝不覆盖；已有 SZZ 标签不重复写；
    REJECT / UNCERTAIN / 空值不写；未命中 SZZ 的提交绝不标 0。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MULTI_REPORT_PREFIX = BASE_DIR / "results" / "label_import_report"


def parse_args():
    p = argparse.ArgumentParser(description="Import reviewed SZZ labels (safe, audit-first)")
    p.add_argument(
        "review_csv", nargs="*", default=["outputs/szz_review.csv"],
        help="审核 CSV 路径，可传多个或含通配符 * 的模式（默认 outputs/szz_review.csv）",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", dest="apply", action="store_false", default=False,
        help="只统计与生成审计报告，不写数据库（默认）",
    )
    mode.add_argument(
        "--apply", dest="apply", action="store_true", default=False,
        help="显式确认后才写数据库；缺省为 dry-run",
    )
    p.add_argument(
        "--report-prefix", default=None,
        help="审计报告路径前缀（默认：单文件 results/szz_import_report，"
             "多文件 results/label_import_report）",
    )
    return p.parse_args()


def expand_review_paths(patterns) -> list:
    """展开通配符与相对路径；去重保序；文件不存在时报错退出。"""
    import glob as globlib

    base = Path(__file__).resolve().parent.parent
    paths = []
    for pat in patterns:
        if any(ch in pat for ch in "*?["):
            target = pat if Path(pat).is_absolute() else str(base / pat)
            matched = sorted(globlib.glob(target.replace("\\", "/")))
            if not matched:
                print(f"[ERROR] 通配符未匹配到任何文件：{pat}")
                sys.exit(2)
            paths.extend(Path(m) for m in matched)
        else:
            target = Path(pat)
            if not target.is_absolute():
                target = base / target
            if not target.exists():
                print(f"[ERROR] 审核文件不存在：{target}")
                sys.exit(2)
            paths.append(target)
    # 去重保序
    seen = set()
    unique = []
    for p in paths:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)
    return unique


def _print_distribution(title, dist):
    if dist is None:
        return
    print(f"{title}:")
    print(f"  defect_label  0={dist['defect_label_0']} "
          f"1={dist['defect_label_1']} NULL={dist['defect_label_null']} "
          f"(total={dist['total']})")
    print(f"  label_source  MANUAL={dist['label_source_MANUAL']} "
          f"DATASET={dist['label_source_DATASET']} "
          f"SZZ={dist['label_source_SZZ']} "
          f"NULL/其他={dist['label_source_null']}")


def main():
    args = parse_args()
    paths = expand_review_paths(args.review_csv)

    from app.finetune.data_source import connect_db
    from app.szz.review_import import (
        apply_import_plan,
        build_import_plan,
        label_distribution,
        merge_plans,
        write_import_reports,
    )

    multi = len(paths) > 1
    prefix = args.report_prefix or (
        str(DEFAULT_MULTI_REPORT_PREFIX) if multi
        else str(BASE_DIR / "results" / "szz_import_report")
    )
    json_path = Path(str(prefix) + ".json")
    csv_path = Path(str(prefix) + ".csv")

    mode = "apply" if args.apply else "dry-run"
    conn = connect_db()
    try:
        before = label_distribution(conn)

        # 逐文件构建计划（只读），多文件时合并去重（按 commit_id）
        plans = [build_import_plan(conn, str(p)) for p in paths]
        plan = plans[0] if len(plans) == 1 else merge_plans(plans)
        s = plan.summary()

        print("=" * 72)
        print(f"SZZ Review Import - {mode.upper()} "
              f"({'%d files' % len(paths) if multi else str(paths[0])})")
        print("=" * 72)
        print(f"review files            : {len(paths)}")
        for p in paths:
            print(f"  - {p}")
        print(f"总审核记录数            : {s['total_rows']}")
        print(f"ACCEPT 数量             : {s['accept_count']}")
        print(f"REJECT 数量             : {s['reject_count']}")
        print(f"UNCERTAIN 数量          : {s['uncertain_count']}")
        print(f"空值（未审核）          : {s['unreviewed_count']}")
        print(f"可写入数量（ACCEPT+NULL）: {s['would_write_szz_positive']}")
        print(f"因已有标签跳过          : {s['skipped_existing_label']} "
              f"(already_szz={s['skip_already_szz']}, conflict={s['skip_label_conflict']})")
        print(f"MANUAL/DATASET 保护数量 : {s['skip_protected_manual_dataset']}")
        print(f"非法/错误记录           : {s['errors']} "
              f"(其中非法 review_result {s['invalid_count']})")
        _print_distribution("写入前标签分布", before)

        if not args.apply:
            write_import_reports(
                plan, mode="dry-run",
                label_before=before, label_after=None,
                json_path=json_path, csv_path=csv_path,
            )
            print("-" * 72)
            print("[DRY-RUN] 未修改数据库。确认审核结果后追加 --apply 执行写入。")
            print(f"审计报告 JSON : {json_path}")
            print(f"审计报告 CSV  : {csv_path}")
            return

        # --apply：逐条二次校验 + 独立事务
        apply_import_plan(conn, plan)
        s = plan.summary()  # apply 后重新统计 applied / errors
        after = label_distribution(conn)
        write_import_reports(
            plan, mode="apply",
            label_before=before, label_after=after,
            json_path=json_path, csv_path=csv_path,
        )
        print("-" * 72)
        print(f"[APPLY] 实际写入 {s['applied']} 行 "
              f"(defect_label=1, label_source=SZZ)")
        print(f"错误/守卫拦截 {s['errors']} 行（详见审计报告）")
        _print_distribution("写入后标签分布", after)
        print(f"审计报告 JSON : {json_path}")
        print(f"审计报告 CSV  : {csv_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
