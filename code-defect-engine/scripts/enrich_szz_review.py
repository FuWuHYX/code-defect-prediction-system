"""Label Review Assistant：LLM 辅助解释 SZZ 审核文件（绝不写库、绝不定标签）。

用法：
    # 全部项目（results/szz/*/review.csv）
    python scripts/enrich_szz_review.py

    # 指定项目
    python scripts/enrich_szz_review.py --only spring-boot-admin

    # 不调用 LLM，仅补齐 project / evidence / fix commit 结构化列
    python scripts/enrich_szz_review.py --no-llm

输出：<results/szz/<project_key>/review_enriched.csv>
    字段：project / commit_hash / fix_commit / confidence / evidence /
          llm_summary / suggested_reason / review_result（人工填写）

安全：LLM 输出只进 CSV 的 llm_summary / suggested_reason 两列；
      review_result 原样保留，未审核行仍为空；本脚本从不连接数据库。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results" / "szz"


def parse_args():
    p = argparse.ArgumentParser(description="LLM-assisted SZZ review enrichment")
    p.add_argument("--projects-root", default=str(RESULTS_DIR),
                   help="results/szz 根目录（默认 results/szz）")
    p.add_argument("--only", nargs="*", default=None,
                   help="只处理指定 project_key")
    p.add_argument("--no-llm", action="store_true",
                   help="不调用 LLM（离线模式，仅结构化整理）")
    return p.parse_args()


def main():
    args = parse_args()

    from app.szz.review_enricher import enrich_review_file

    root = Path(args.projects_root)
    if not root.exists():
        print(f"[ERROR] 目录不存在：{root}（请先运行 scripts/run_szz_batch.py）")
        sys.exit(2)

    project_dirs = sorted(
        d for d in root.iterdir()
        if d.is_dir() and (d / "review.csv").exists()
    )
    if args.only:
        wanted = set(args.only)
        project_dirs = [d for d in project_dirs if d.name in wanted]
    if not project_dirs:
        print("[ERROR] 未找到任何 results/szz/<project_key>/review.csv")
        sys.exit(2)

    llm_generate = None
    if not args.no_llm:
        try:
            from app.llm.factory import build_llm_client

            client = build_llm_client()

            def llm_generate(messages):
                resp = client.generate(messages)
                return resp.content
        except Exception as e:  # noqa: BLE001 - LLM 未配置时降级为离线整理
            print(f"[WARN] LLM 不可用（{e}），降级为 --no-llm 模式")

    print("=" * 64)
    print("Label Review Assistant (LLM assists explanation ONLY)")
    print("LLM never writes DB and never decides labels.")
    print("=" * 64)

    from app.finetune.data_source import connect_db, fetch_project_local_path

    conn = connect_db()
    total = {"enriched": 0, "llm_failed": 0, "already_reviewed": 0}
    try:
        for d in project_dirs:
            key = d.name
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM project WHERE project_key = %s AND is_deleted = 0",
                    (key,),
                )
                row = cur.fetchone()
            repo_dir = None
            if row:
                local = fetch_project_local_path(conn, int(row["id"]))
                if local:
                    from app.git.git_utils import resolve_repo_dir
                    try:
                        repo_dir = str(resolve_repo_dir(local))
                    except Exception:  # noqa: BLE001
                        repo_dir = None

            _rows, stats = enrich_review_file(
                review_csv=d / "review.csv",
                evidence_csv=d / "evidence.csv",
                project_key=key,
                repo_dir=repo_dir,
                llm_generate=llm_generate,
                output_csv=d / "review_enriched.csv",
            )
            total["enriched"] += stats.enriched
            total["llm_failed"] += stats.llm_failed
            total["already_reviewed"] += stats.already_reviewed
            print(f"[OK] {key}: rows={stats.total_rows} "
                  f"llm_ok={stats.enriched} llm_failed={stats.llm_failed} "
                  f"-> {d / 'review_enriched.csv'}")
    finally:
        conn.close()

    print("-" * 64)
    print(f"llm_enriched={total['enriched']} llm_failed={total['llm_failed']} "
          f"already_reviewed(保留)={total['already_reviewed']}")
    print("\n[下一步（人工）] 打开各项目 review_enriched.csv，填写 review_result：")
    print("  ACCEPT / REJECT / UNCERTAIN")
    print("[导入] python scripts/import_szz_review.py results/szz/*/review_enriched.csv --dry-run")


if __name__ == "__main__":
    main()
