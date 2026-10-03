"""Safe Negative 候选导出（候选而已，绝不自动写 defect_label=0）。

用法：
    python scripts/export_negative_candidates.py                     # 全部项目
    python scripts/export_negative_candidates.py --only spring-petclinic
    python scripts/export_negative_candidates.py --max-changed-lines 300

输出：
    results/negatives/<project_key>/negative_candidates.csv
    results/negatives/negative_candidates_all.csv（合并）
    results/negative_candidates_report.json

规则见 app/data_collection/negative_candidates.py：
    非 bug-fix / 非 revert / 非 merge / 非 SZZ 追溯 / 有源码变更 /
    修改规模合理；项目有 SZZ 产物时标记 HIGH_CONFIDENCE_NEGATIVE。
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE_DIR = Path(__file__).resolve().parent.parent
NEGATIVES_DIR = BASE_DIR / "results" / "negatives"
REPORT_JSON = BASE_DIR / "results" / "negative_candidates_report.json"


def parse_args():
    p = argparse.ArgumentParser(description="Export safe negative candidates")
    p.add_argument("--only", nargs="*", default=None,
                   help="只处理指定 project_key（默认全部有 local_path 的项目）")
    p.add_argument("--max-changed-lines", type=int, default=200,
                   help="added+deleted 上限（默认 200）")
    p.add_argument("--max-files", type=int, default=20,
                   help="changed_files 上限（默认 20）")
    return p.parse_args()


def main():
    args = parse_args()

    from app.data_collection.negative_candidates import (
        collect_inputs_for_project,
        select_negative_candidates,
        write_negative_csv,
    )
    from app.finetune.data_source import connect_db

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, project_key FROM project "
                "WHERE is_deleted = 0 ORDER BY id"
            )
            projects = [(int(r["id"]), r["project_key"]) for r in cur.fetchall()]

        if args.only:
            wanted = set(args.only)
            projects = [p for p in projects if p[1] in wanted]

        print("=" * 64)
        print("Safe Negative Candidates (candidate-only, never auto label 0)")
        print("=" * 64)

        all_rows = []
        entries = []
        for pid, key in projects:
            try:
                inp = collect_inputs_for_project(conn, pid, key)
                rows = select_negative_candidates(
                    inp,
                    max_changed_lines=args.max_changed_lines,
                    max_files=args.max_files,
                )
                path = write_negative_csv(
                    rows, NEGATIVES_DIR / key / "negative_candidates.csv"
                )
                high = sum(1 for r in rows if r["negative_flag"] == "HIGH_CONFIDENCE_NEGATIVE")
                all_rows.extend(rows)
                entries.append({
                    "project_key": key, "project_id": pid, "status": "SUCCESS",
                    "candidates": len(rows), "high_confidence": high,
                    "szz_artifacts_present": inp.szz_artifacts_present,
                    "csv": str(path),
                })
                print(f"[OK] {key}: candidates={len(rows)} high={high}")
            except Exception as e:  # noqa: BLE001 - 单项目失败隔离
                entries.append({
                    "project_key": key, "project_id": pid,
                    "status": "FAILED", "error": str(e)[:300],
                })
                print(f"[ERR] {key}: {e}")

        merged = write_negative_csv(
            all_rows, NEGATIVES_DIR / "negative_candidates_all.csv"
        )
        report = {
            "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "policy": (
                "candidates only; NOT written to defect_label; "
                "human review required before use as negative samples"
            ),
            "thresholds": {
                "max_changed_lines": args.max_changed_lines,
                "max_files": args.max_files,
            },
            "total_candidates": len(all_rows),
            "high_confidence": sum(
                1 for r in all_rows if r["negative_flag"] == "HIGH_CONFIDENCE_NEGATIVE"
            ),
            "merged_csv": str(merged),
            "projects": entries,
        }
        REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
        with open(REPORT_JSON, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    finally:
        conn.close()

    print("-" * 64)
    print(f"total_candidates={report['total_candidates']} "
          f"high_confidence={report['high_confidence']}")
    print(f"merged: {merged}")
    print(f"report: {REPORT_JSON}")
    print("\n[提示] 候选确认流程与正样本相同：人工在 CSV 中填写 review_result，")
    print("确认后的负样本经审核流程写入（label_source=MANUAL），绝不自动标 0。")


if __name__ == "__main__":
    main()
