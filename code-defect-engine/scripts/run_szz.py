"""SZZ 缺陷诱导提交候选识别（项目级 CLI，默认不写数据库）。

用法：
    python scripts/run_szz.py --project-id 3
    python scripts/run_szz.py --project-id 3 --limit 50 --min-confidence MEDIUM
    python scripts/run_szz.py --project-id 3 --since 2020-01-01 --until 2025-01-01
    python scripts/run_szz.py --project-id 3 --force-refresh

产物：
    results/szz_bugfix_candidates.csv / .json（Bug-fix 审计）
    outputs/szz_inducing_candidates.csv（inducing 候选）
    outputs/szz_evidence.csv（逐行 blame 证据）
    outputs/szz_review.csv（人工审核工作文件）
    results/szz_report.json（统计报告）
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_args():
    p = argparse.ArgumentParser(description="Run SZZ bug-inducing candidate analysis")
    p.add_argument("--project-id", type=int, required=True)
    p.add_argument("--limit", type=int, default=None,
                   help="最多处理多少个 Bug-fix Commit（审计文件仍导出全量）")
    p.add_argument("--since", default=None, help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--until", default=None, help="截止日期 YYYY-MM-DD（含）")
    p.add_argument("--min-confidence", choices=["LOW", "MEDIUM", "HIGH"],
                   default="LOW", help="候选/审核文件的最低置信度（evidence 不筛选）")
    p.add_argument("--force-refresh", action="store_true",
                   help="忽略 data/szz 缓存，重新执行 git diff/blame")
    return p.parse_args()


def main():
    args = parse_args()
    from app.szz.exporter import export_all
    from app.szz.pipeline import run_szz

    started = time.time()
    result = run_szz(
        args.project_id,
        limit=args.limit,
        since=args.since,
        until=args.until,
        min_confidence=args.min_confidence,
        force_refresh=args.force_refresh,
    )
    paths = export_all(result)
    elapsed = time.time() - started

    r = result.report
    print("=" * 64)
    print("SZZ Analysis Report (candidate-only, no labels written)")
    print("=" * 64)
    print(f"project               : {r['project']['project_id']} "
          f"{r['project']['project_name']} ({r['project']['local_path']})")
    print(f"commit_total          : {r['commit_total']}")
    print(f"bugfix_candidates     : {r['bugfix_candidate_count']}")
    print(f"processed_fix_commits : {r['processed_fix_commit_count']} "
          f"(failed={r['failed_fix_commits']}, root_skipped={r['skipped_fix_root']})")
    print(f"deleted_code_lines    : {r['deleted_code_lines_analyzed']} "
          f"(ws_only={r['whitespace_only_lines']}, blank={r['blank_lines']}, "
          f"comment={r['comment_evidence_lines']})")
    print(f"blame                 : success={r['blame_success_count']} "
          f"failed={r['blame_failure_count']} total={r['total_blame_lines']}")
    print(f"dropped               : self={r['dropped_self_commit']} "
          f"future_time={r['dropped_future_time']} db_missing={r['db_missing_evidence']}")
    dist = r["confidence_distribution"]
    print(f"inducing candidates   : unique={r['unique_inducing_candidates']} "
          f"exported={r['exported_candidates']} "
          f"(HIGH={dist['HIGH']} MEDIUM={dist['MEDIUM']} LOW={dist['LOW']})")
    print(f"labels                : unlabeled={r['unlabeled_inducing_candidates']} "
          f"conflict_with_negative={r['existing_label_conflicts']} "
          f"already_positive={r['existing_positive_consistent']}")
    print(f"cache                 : {r['cache']}")
    print(f"errors                : {r['error_count']} (details in report json)")
    print(f"runtime               : {elapsed:.1f}s")
    print("-" * 64)
    for key in ("bugfix_csv", "candidates_csv", "evidence_csv",
                "review_csv", "report_json"):
        print(f"  {paths[key]}")
    print("\n[OK] 候选已导出。人工审核 outputs/szz_review.csv 后，"
          "使用 scripts/import_szz_review.py（默认 dry-run）。")


if __name__ == "__main__":
    main()
