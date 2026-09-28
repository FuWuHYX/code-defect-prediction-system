"""批量 SZZ：对 projects.yaml 中全部项目逐个执行 SZZ 候选识别。

每项目独立产物目录 results/szz/<project_key>/：
    bugfix_candidates.csv    Bug-fix 审计
    inducing_candidates.csv  inducing 候选
    evidence.csv             逐行 blame 证据
    review.csv               人工审核工作文件
    report.json              项目级统计报告

安全约束：
    - 候选绝不自动写 defect_label=1（run_szz 本身 candidate-only）；
    - 单项目失败不终止整批；
    - 汇总报告 results/szz_batch_report.json。
"""

import argparse
import json
import sys
import time
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SZZ_BATCH_DIR_NAME = "szz"
BATCH_REPORT = Path(__file__).resolve().parent.parent / "results" / "szz_batch_report.json"


def parse_args():
    p = argparse.ArgumentParser(description="Run SZZ for all configured projects")
    p.add_argument("--config", default=None,
                   help="projects.yaml 路径（默认 data/projects.yaml）")
    p.add_argument("--only", nargs="*", default=None,
                   help="只处理指定 project_key（默认全部已启用项目）")
    p.add_argument("--limit", type=int, default=None,
                   help="每项目最多处理多少个 Bug-fix Commit")
    p.add_argument("--since", default=None, help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--until", default=None, help="截止日期 YYYY-MM-DD（含）")
    p.add_argument("--min-confidence", choices=["LOW", "MEDIUM", "HIGH"],
                   default="LOW")
    p.add_argument("--force-refresh", action="store_true",
                   help="忽略 data/szz 缓存重新执行 blame")
    return p.parse_args()


def _resolve_projects(args):
    """返回 [(project_key, project_id)]；只取 DB 中存在且配置了 local_path 的项目。"""
    from app.finetune.data_source import connect_db
    from app.data_collection.config_loader import load_projects_yaml

    if args.config:
        specs = load_projects_yaml(args.config)
        wanted = [s.name for s in specs]
    else:
        wanted = None  # 全部 DB 项目

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, project_key, project_name, local_path FROM project "
                "WHERE is_deleted = 0 ORDER BY id"
            )
            rows = list(cur.fetchall())
    finally:
        conn.close()

    out = []
    for r in rows:
        key = r["project_key"]
        if wanted is not None and key not in set(wanted):
            continue
        if not (r.get("local_path") or "").strip():
            print(f"[SKIP] {key}: 项目未配置 local_path")
            continue
        out.append((key, int(r["id"]), r["local_path"]))
    return out


def main():
    args = parse_args()
    from app.szz.exporter import export_all
    from app.szz.pipeline import run_szz

    projects = _resolve_projects(args)
    if args.only:
        wanted = set(args.only)
        projects = [p for p in projects if p[0] in wanted]

    print("=" * 64)
    print("SZZ Batch (candidate-only, no labels written)")
    print("=" * 64)
    for key, pid, _lp in projects:
        print(f"  - {key} (project_id={pid})")

    results_dir = Path(__file__).resolve().parent.parent / "results"
    batch_started = time.time()
    entries = []

    for key, pid, _lp in projects:
        out_dir = results_dir / SZZ_BATCH_DIR_NAME / key
        entry = {
            "project_key": key, "project_id": pid, "status": "SUCCESS",
            "artifacts": {},
        }
        started = time.time()
        try:
            result = run_szz(
                pid,
                limit=args.limit,
                since=args.since,
                until=args.until,
                min_confidence=args.min_confidence,
                force_refresh=args.force_refresh,
            )
            paths = export_all(
                result,
                bugfix_csv=out_dir / "bugfix_candidates.csv",
                bugfix_json=out_dir / "bugfix_candidates.json",
                candidates_csv=out_dir / "inducing_candidates.csv",
                evidence_csv=out_dir / "evidence.csv",
                review_csv=out_dir / "review.csv",
                report_json=out_dir / "report.json",
            )
            entry["artifacts"] = paths
            r = result.report
            entry.update({
                "commit_total": r["commit_total"],
                "bugfix_candidates": r["bugfix_candidate_count"],
                "inducing_candidates": r["unique_inducing_candidates"],
                "confidence_distribution": r["confidence_distribution"],
                "error_count": r["error_count"],
                "runtime_seconds": round(time.time() - started, 1),
            })
            print(f"[OK] {key}: fixes={r['bugfix_candidate_count']} "
                  f"candidates={r['unique_inducing_candidates']} "
                  f"({entry['runtime_seconds']}s)")
        except Exception as e:  # noqa: BLE001 - 单项目失败隔离
            entry["status"] = "FAILED"
            entry["error"] = str(e)[:500]
            print(f"[ERR] {key}: {e}")

        entries.append(entry)

    report = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_runtime_seconds": round(time.time() - batch_started, 1),
        "label_policy": "candidate-only; labels require human review ACCEPT + --apply",
        "min_confidence": args.min_confidence,
        "projects": entries,
    }
    BATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(BATCH_REPORT, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    ok = sum(1 for e in entries if e["status"] == "SUCCESS")
    failed = len(entries) - ok
    print("-" * 64)
    print(f"projects={len(entries)} success={ok} failed={failed}")
    print(f"batch report: {BATCH_REPORT}")
    print("\n[OK] 候选产物已生成。下一步：")
    print("  1) python scripts/enrich_szz_review.py   # LLM 辅助解释（可选）")
    print("  2) 人工填写 review_result（ACCEPT/REJECT/UNCERTAIN）")
    print("  3) python scripts/import_szz_review.py results/szz/*/review.csv --dry-run")


if __name__ == "__main__":
    main()
