"""LLM 解释预热：为演示用 commit 批量预生成并缓存六段解释。

用法：
    python scripts/warmup_llm.py 62 88 130
    python scripts/warmup_llm.py 62 88 --force        # 忽略缓存强制刷新
    python scripts/warmup_llm.py 62 --top-n 10

幂等：默认命中已有缓存（不重复调用付费 LLM）；--force 才重新调用并覆盖缓存。
真实 LLM 不可用时，因编排默认允许兜底，会落本地规则解释（provider=local-fallback），
预热仍算成功——演示现场不依赖外网大模型也能稳定出结果。
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def parse_args():
    p = argparse.ArgumentParser(description="Warm up LLM risk explanations")
    p.add_argument("commit_ids", nargs="+", type=int,
                   help="要预热的 commit_info.id 列表")
    p.add_argument("--top-n", type=int, default=None,
                   help="SHAP Top-N（默认沿用引擎默认值）")
    p.add_argument("--force", action="store_true",
                   help="忽略已有缓存强制重新调用 LLM 并覆盖缓存")
    return p.parse_args()


def main():
    args = parse_args()

    from app.fusion.online_predict import DEFAULT_TOP_N
    from app.llm.orchestrator import execute_llm_explanation

    top_n = args.top_n if args.top_n else DEFAULT_TOP_N
    print("=" * 64)
    print(f"LLM explanation warmup | commits={len(args.commit_ids)} "
          f"top_n={top_n} force={args.force}")
    print("=" * 64)

    ok = 0
    for cid in args.commit_ids:
        started = time.time()
        try:
            resp = execute_llm_explanation(
                cid, top_n=top_n,
                force_refresh=args.force,
                allow_fallback=True,
            )
        except Exception as e:  # noqa: BLE001 - CLI 单条失败隔离
            elapsed = time.time() - started
            print(f"[ERR] commit {cid}: {type(e).__name__}: {e} "
                  f"({elapsed:.1f}s)")
            continue

        elapsed = time.time() - started
        cached = "CACHE" if resp.cached else "LLM"
        print(f"[OK] commit {cid}: risk={resp.risk_level} "
              f"provider={resp.llm_provider} model={resp.llm_model} "
              f"source={cached} ({elapsed:.1f}s)")
        ok += 1

    total = len(args.commit_ids)
    print("-" * 64)
    print(f"warmup done: success={ok} failed={total - ok} total={total}")
    if ok < total:
        sys.exit(1)


if __name__ == "__main__":
    main()