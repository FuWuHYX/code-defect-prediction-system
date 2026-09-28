"""多项目批量采集入口。

流程：
    data/projects.yaml
      → 逐项目 clone / pull（复用 repository_service 的白名单与硬超时）
      → Commit 解析（project_id + commit_hash 唯一，断点续采）
      → Diff 解析 → commit_file
      → 15 维 JIT 特征 → feature_data
      → results/project_collection_report.json

用法：
    python scripts/collect_projects.py                       # 全部项目
    python scripts/collect_projects.py --only spring-boot-admin
    python scripts/collect_projects.py --skip-features       # 只采 commit+diff
    python scripts/collect_projects.py --config data/projects.yaml

安全约束：
    - 不写任何 defect_label（采集样本全部 NULL，等待 SZZ + 人工审核）；
    - 单项目失败不终止全部任务；
    - 重跑幂等（已存在 commit 自动跳过）。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "data" / "projects.yaml"


def parse_args():
    p = argparse.ArgumentParser(description="Multi-project data collection")
    p.add_argument("--config", default=str(DEFAULT_CONFIG),
                   help="projects.yaml 路径（默认 data/projects.yaml）")
    p.add_argument("--only", nargs="*", default=None,
                   help="只采集指定 name 的项目（默认全部）")
    p.add_argument("--skip-features", action="store_true",
                   help="跳过 JIT 特征提取（只采 commit + diff，加速首轮采集）")
    return p.parse_args()


def main():
    args = parse_args()

    from app.data_collection.collector import connect_db_write, run_collection
    from app.data_collection.config_loader import load_projects_yaml

    specs = load_projects_yaml(args.config)
    if args.only:
        wanted = set(args.only)
        missing = wanted - {s.name for s in specs}
        if missing:
            print(f"[ERROR] --only 指定的项目不在配置中：{sorted(missing)}")
            sys.exit(2)
        specs = [s for s in specs if s.name in wanted]
        if not specs:
            print("[ERROR] 过滤后没有可采集的项目")
            sys.exit(2)

    print("=" * 64)
    print("Multi-Project Collection")
    print("=" * 64)
    for s in specs:
        print(f"  - {s.name:24s} {s.url}  branch={s.branch} "
              f"max_commits={s.max_commits}")
    print(f"  skip_features: {args.skip_features}")
    print("  label policy : defect_label stays NULL (SZZ + human review only)")

    report = run_collection(specs, skip_features=args.skip_features)

    print("-" * 64)
    print(f"projects={report['totals']['projects']} "
          f"success={report['totals']['success']} "
          f"failed={report['totals']['failed']}")
    print(f"commits_inserted={report['totals']['commits_inserted']} "
          f"files_inserted={report['totals']['files_inserted']} "
          f"features_extracted={report['totals']['features_extracted']}")
    print(f"report: results/project_collection_report.json")
    for p in report["projects"]:
        flag = "OK " if p["status"] == "SUCCESS" else "ERR"
        print(f"  [{flag}] {p['name']}: commits+{p['commits_inserted']} "
              f"skip={p['commits_skipped']} feat+{p['features_extracted']} "
              f"{('err=' + p['error'][:80]) if p['error'] else ''}")
    failed = [p["name"] for p in report["projects"] if p["status"] == "FAILED"]
    if failed:
        print(f"\n[WARN] 失败项目（不影响其余项目）：{failed}")
        sys.exit(1)
    print("\n[OK] 采集完成。下一步：python scripts/run_szz_batch.py")


if __name__ == "__main__":
    main()
