#!/usr/bin/env python3
"""
负样本候选 -> 人工审核 -> 安全写库（label_source=MANUAL）。

两阶段，绝不自动标 0：

  阶段 1（准备审核文件，分层抽样，按各项目正样本数配额）：
    python scripts/import_negative_candidates.py --prepare
      读 results/negatives/negative_candidates_all.csv
      写 results/negatives/negative_review_sample.csv（Excel 可直接打开）

  人工在 CSV 的 review_result 列填写 CONFIRMED（不认可的行留空或写 REJECTED）。

  阶段 2（默认 dry-run，只汇总不写库）：
    python scripts/import_negative_candidates.py
  确认无误后真正写入：
    python scripts/import_negative_candidates.py --apply

安全保护：
  * 只写 review_result=CONFIRMED 的行；
  * UPDATE 自带 defect_label IS NULL 条件，绝不覆盖 SZZ/MANUAL/DATASET 标签；
  * 每批限定 project_id，防止跨项目误写。
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE_DIR = Path(__file__).resolve().parents[1]
NEG_DIR = BASE_DIR / "results" / "negatives"
DEFAULT_ALL = NEG_DIR / "negative_candidates_all.csv"
DEFAULT_SAMPLE = NEG_DIR / "negative_review_sample.csv"

FIELDS = [
    "project", "project_id", "commit_id", "commit_hash", "commit_time",
    "commit_message", "la", "ld", "changed_files", "changed_lines",
    "szz_artifacts_present", "negative_flag", "review_result", "review_note",
]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="人工审核后的负样本安全写库")
    p.add_argument("--prepare", action="store_true",
                   help="阶段1：从全量候选分层抽样生成审核 CSV")
    p.add_argument("--input", default=str(DEFAULT_ALL),
                   help="--prepare 时的全量候选 CSV")
    p.add_argument("--sample-out", default=str(DEFAULT_SAMPLE),
                   help="审核 CSV 输出/读取路径")
    p.add_argument("--ratio", type=float, default=3.0,
                   help="目标负样本/正样本比例（默认 3.0）")
    p.add_argument("--total", type=int, default=None,
                   help="硬性总条数上限（默认 = 正样本总数 * ratio）")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--apply", action="store_true",
                   help="真正写库；默认仅 dry-run 汇总")
    return p.parse_args()


def _read_csv(path: Path) -> List[dict]:
    if not path.exists():
        sys.exit(f"[FATAL] 文件不存在: {path}")
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _write_csv(rows: List[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def prepare(args: argparse.Namespace) -> None:
    from app.finetune.data_source import connect_db

    rows = _read_csv(Path(args.input))
    by_project: Dict[str, List[dict]] = defaultdict(list)
    for r in rows:
        by_project[r["project"]].append(r)

    conn = connect_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT p.project_key AS k, "
                "SUM(CASE WHEN ci.defect_label = 1 THEN 1 ELSE 0 END) AS pos "
                "FROM project p LEFT JOIN commit_info ci "
                "ON ci.project_id = p.id AND ci.is_deleted = 0 "
                "WHERE p.is_deleted = 0 GROUP BY p.id, p.project_key"
            )
            pos_by_key = {r["k"]: int(r["pos"] or 0) for r in cur.fetchall()}
    finally:
        conn.close()

    total_pos = sum(pos_by_key.get(k, 0) for k in by_project)
    target_total = args.total or max(1, int(round(total_pos * args.ratio)))
    print(f"全库正样本={total_pos}，抽样目标负样本={target_total}（ratio={args.ratio}）")

    # 权重 = 正样本数 + 1（无正样本项目给最小份额），迭代分配并封顶于可用量
    keys = list(by_project)
    weights = {k: pos_by_key.get(k, 0) + 1 for k in keys}
    quota: Dict[str, int] = {}
    remaining = set(keys)
    budget = target_total
    while remaining and budget > 0:
        wsum = sum(weights[k] for k in remaining)
        new_remaining = set()
        for k in list(remaining):
            share = int(round(budget * weights[k] / wsum)) if wsum else 0
            avail = len(by_project[k]) - quota.get(k, 0)
            take = min(share, avail)
            quota[k] = quota.get(k, 0) + take
            budget -= take
            if quota.get(k, 0) < len(by_project[k]):
                new_remaining.add(k)
        if new_remaining == remaining:
            # 收敛保护：按可用量比例再分一轮剩余预算
            for k in list(remaining):
                avail = len(by_project[k]) - quota.get(k, 0)
                take = min(budget, avail)
                quota[k] = quota.get(k, 0) + take
                budget -= take
                if budget <= 0:
                    break
            break
        remaining = new_remaining

    rng = random.Random(args.seed)
    sampled: List[dict] = []
    print(f"{'project':<28}{'pos':>6}{'avail':>8}{'sample':>8}")
    for k in keys:
        pool = by_project[k]
        n = min(quota.get(k, 0), len(pool))
        pick = rng.sample(pool, n) if n < len(pool) else list(pool)
        for r in pick:
            r.setdefault("review_result", "")
            r.setdefault("review_note", "")
        sampled.extend(pick)
        print(f"{k:<28}{pos_by_key.get(k,0):>6}{len(pool):>8}{n:>8}")

    rng.shuffle(sampled)
    out = Path(args.sample_out)
    _write_csv(sampled, out)
    print("-" * 60)
    print(f"已写出审核文件: {out}（共 {len(sampled)} 行）")
    print("请在 Excel 中打开，抽查 commit_message，把认可行的 review_result 填为 CONFIRMED，")
    print("然后运行：python scripts/import_negative_candidates.py （先 dry-run）")


def import_review(args: argparse.Namespace) -> None:
    from app.finetune.data_source import connect_db

    rows = _read_csv(Path(args.sample_out))
    confirmed = [
        r for r in rows
        if (r.get("review_result") or "").strip().upper() == "CONFIRMED"
    ]
    by_project: Dict[str, List[dict]] = defaultdict(list)
    for r in confirmed:
        by_project[r["project"]].append(r)

    print(f"审核文件 CONFIRMED 行数: {len(confirmed)} / {len(rows)}")
    print(f"{'project':<28}{'confirmed':>10}")
    for k in sorted(by_project):
        print(f"{k:<28}{len(by_project[k]):>10}")

    if not confirmed:
        sys.exit("[STOP] 没有 review_result=CONFIRMED 的行，未连接数据库。")

    conn = connect_db()
    written = 0
    skipped = 0
    try:
        with conn.cursor() as cur:
            for key, items in by_project.items():
                pid = int(items[0]["project_id"])
                ids = [int(r["commit_id"]) for r in items]
                # IS NULL 保护：绝不覆盖 SZZ/MANUAL/DATASET 已有标签
                sql = (
                    "UPDATE commit_info SET defect_label = 0, "
                    "label_source = 'MANUAL', update_time = NOW() "
                    "WHERE project_id = %s AND is_deleted = 0 "
                    "AND defect_label IS NULL AND id = %s"
                )
                proj_written = 0
                for cid in ids:
                    cur.execute(sql, (pid, cid))
                    proj_written += cur.rowcount
                written += proj_written
                skipped += len(ids) - proj_written
            if args.apply:
                conn.commit()
            else:
                conn.rollback()
    finally:
        conn.close()

    # dry-run 时 rowcount 仍可反映“本会写入”的行数（事务随后回滚）
    print("-" * 60)
    print(f"匹配 defect_label IS NULL 可写行数: {written}；已被标注跳过: {skipped}")
    if args.apply:
        print(f"[DONE] 已写入 defect_label=0 / label_source=MANUAL：{written} 行")
    else:
        print("[DRY-RUN] 未写库。确认数量无误后加 --apply 执行。")


def main() -> None:
    args = parse_args()
    if args.prepare:
        prepare(args)
    else:
        import_review(args)


if __name__ == "__main__":
    main()
