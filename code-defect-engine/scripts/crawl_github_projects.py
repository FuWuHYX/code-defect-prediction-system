"""GitHub 仓库爬虫：搜索适合做 JIT 缺陷分析的仓库，生成 projects.yaml。

只负责「发现仓库 -> 生成文件」，绝不 clone、不写数据库；
生成的 yaml 交给 collect_projects.py 审核后导入：
    python scripts/crawl_github_projects.py --limit 10
    # 人工检查 data/projects.crawled.yaml，删掉不想要的
    python scripts/collect_projects.py --config data/projects.crawled.yaml

用法：
    python scripts/crawl_github_projects.py
    python scripts/crawl_github_projects.py --query "language:java topic:spring-boot stars:200..5000"
    python scripts/crawl_github_projects.py --language python --min-stars 300 --limit 20
    python scripts/crawl_github_projects.py --merge          # 合并进 data/projects.yaml
    # 可选：设置 GITHUB_TOKEN 环境变量可把搜索限额从 10 次/分提到 30 次/分

默认筛选（适合本系统的中小型、长期维护、fix 提交密集仓库）：
    非 fork / 非归档 / 非禁用、有默认分支、体积适中、近期有推送。
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = BASE_DIR / "data" / "projects.crawled.yaml"
DEFAULT_CONFIG = BASE_DIR / "data" / "projects.yaml"

API_URL = "https://api.github.com/search/repositories"
NAME_PATTERN = re.compile(r"[^A-Za-z0-9_-]+")
# GitHub 搜索单次最多 100 条，未认证每小时 10 次搜索请求（每次最多取 100 条）
PAGE_SIZE = 50


def parse_args():
    p = argparse.ArgumentParser(description="Crawl GitHub repos into projects.yaml")
    p.add_argument(
        "--query", default=None,
        help="完整 GitHub 搜索语法（指定后忽略 --language/--min-stars 等便捷参数），"
             "例如 'language:java topic:spring-boot stars:200..5000'",
    )
    p.add_argument("--language", default="java", help="主语言（默认 java）")
    p.add_argument("--min-stars", type=int, default=200, help="最低 star（默认 200）")
    p.add_argument("--max-stars", type=int, default=8000,
                   help="最高 star（默认 8000，避开超大仓库）")
    p.add_argument("--pushed-after", default=None,
                   help="近期推送下限 YYYY-MM-DD（默认近 18 个月）")
    p.add_argument("--min-size-kb", type=int, default=500,
                   help="仓库体积下限 KB（默认 500，滤掉空壳练习库）")
    p.add_argument("--max-size-kb", type=int, default=80000,
                   help="仓库体积上限 KB（默认 80000，约 80MB，避免 clone 过慢）")
    p.add_argument("--limit", type=int, default=10, help="最多生成多少个项目（默认 10）")
    p.add_argument("--max-commits", type=int, default=800,
                   help="写入 yaml 的单项目采集上限（默认 800）")
    p.add_argument("--output", default=str(DEFAULT_OUTPUT),
                   help=f"输出文件（默认 {DEFAULT_OUTPUT}）")
    p.add_argument("--merge", action="store_true",
                   help="合并进现有 data/projects.yaml（按 name 去重），而非写独立文件")
    return p.parse_args()


def build_query(args) -> str:
    if args.query:
        return args.query
    pushed_after = args.pushed_after or (
        datetime.now(timezone.utc) - timedelta(days=540)
    ).strftime("%Y-%m-%d")
    parts = [
        f"language:{args.language}",
        f"stars:{args.min_stars}..{args.max_stars}",
        f"size:{args.min_size_kb}..{args.max_size_kb}",
        f"pushed:>{pushed_after}",
        "fork:false",
    ]
    return " ".join(parts)


def github_search(query: str, limit: int):
    """分页调用 GitHub Search API，返回原始仓库 dict 列表。"""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "code-defect-prediction-crawler",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    results, page, fetched = [], 1, 0
    while fetched < limit:
        per_page = min(PAGE_SIZE, limit - fetched)
        params = urllib.parse.urlencode({
            "q": query, "sort": "stars", "order": "desc",
            "per_page": per_page, "page": page,
        })
        req = urllib.request.Request(f"{API_URL}?{params}", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                reset = e.headers.get("X-RateLimit-Reset")
                tip = ""
                if reset:
                    tip = "，重置时间：" + datetime.fromtimestamp(
                        int(reset), tz=timezone.utc).strftime("%H:%M:%S UTC")
                raise SystemExit(
                    f"GitHub API 限流（未认证限额 10 次搜索/小时{tip}）。"
                    "请稍后再试，或设置环境变量 GITHUB_TOKEN 后重试。"
                )
            raise SystemExit(f"GitHub API 请求失败 HTTP {e.code}: {e.read()[:200]!r}")
        except urllib.error.URLError as e:
            raise SystemExit(f"无法访问 GitHub API（网络问题）：{e.reason}")

        batch = payload.get("items", [])
        if not batch:
            break
        results.extend(batch)
        fetched += len(batch)
        if len(batch) < per_page:
            break
        page += 1
        if page <= 99 and fetched < limit:
            time.sleep(1.0)  # 礼貌限速，避免触发未认证 10 次/分的次级限制
    return results[:limit]


def sanitize_name(repo_name: str, used: set) -> str:
    """GitHub 仓库名允许 '.' 等 yaml 白名单之外的字符，统一替换并去重。"""
    name = NAME_PATTERN.sub("-", repo_name).strip("-_").lower()
    base, i = name, 2
    while name in used:
        name = f"{base}-{i}"
        i += 1
    used.add(name)
    return name


def clean_text(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:limit]


def to_yaml_entry(item: dict, name: str, max_commits: int) -> dict:
    entry = {
        "name": name,
        "url": item["clone_url"],
        "branch": item.get("default_branch") or "main",
        "language": (item.get("language") or "java").lower(),
        "description": clean_text(item.get("description") or "") or item["full_name"],
        "max_commits": max_commits,
    }
    return entry


def render_yaml(entries: list) -> str:
    """手工渲染：保证中文注释可读、布尔/数字格式与现有 projects.yaml 一致。"""
    lines = [
        "# 由 scripts/crawl_github_projects.py 自动生成，导入前请人工审核。",
        "# 导入命令：",
        "#   python scripts/collect_projects.py --config data/projects.crawled.yaml",
        "# 安全约束同 data/projects.yaml；本文件不含任何标签。",
        f"# 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "projects:",
    ]
    for e in entries:
        desc = e["description"].replace('"', "'")
        lines.extend([
            f"  - name: {e['name']}",
            f"    url: {e['url']}",
            f"    branch: {e['branch']}",
            f"    language: {e['language']}",
            f'    description: "{desc}"',
            f"    max_commits: {e['max_commits']}",
        ])
    lines.append("")
    return "\n".join(lines)


def load_existing_names(path: Path) -> set:
    try:
        import yaml
        with open(path, "r", encoding="utf-8") as fh:
            payload = yaml.safe_load(fh) or {}
        return {p.get("name") for p in payload.get("projects", []) if p.get("name")}
    except FileNotFoundError:
        return set()


def main():
    args = parse_args()
    query = build_query(args)
    output = Path(args.output)

    print("=" * 64)
    print("GitHub repository crawler -> projects.yaml")
    print("=" * 64)
    print(f"query : {query}")
    print(f"limit : {args.limit}")

    items = github_search(query, args.limit)
    # 双保险：再过滤一次 API 侧条件（fork/archived/disabled/默认分支）
    items = [
        it for it in items
        if not it.get("fork") and not it.get("archived")
        and not it.get("disabled") and it.get("default_branch")
    ]

    if args.merge:
        output = DEFAULT_CONFIG
    output.parent.mkdir(parents=True, exist_ok=True)

    used = load_existing_names(output) if args.merge else set()
    # 本批次内部去重（同名不同 owner 的仓库）
    pairs, seen_urls = [], set()
    for it in items:
        if it["clone_url"] in seen_urls:
            continue
        seen_urls.add(it["clone_url"])
        name = sanitize_name(it["name"], used)
        pairs.append((to_yaml_entry(it, name, args.max_commits), it))
    entries = [e for e, _ in pairs]

    if not entries:
        print("[WARN] 未筛选到任何仓库，请放宽 --min-stars/--max-size-kb 等条件")
        return

    if args.merge and output.exists():
        import yaml
        with open(output, "r", encoding="utf-8") as fh:
            old = yaml.safe_load(fh) or {}
        old_projects = old.get("projects", [])
        old_projects.extend(entries)
        old["projects"] = old_projects
        text = yaml.safe_dump(old, allow_unicode=True, sort_keys=False, indent=2)
    else:
        text = render_yaml(entries)

    with open(output, "w", encoding="utf-8") as fh:
        fh.write(text)

    print("-" * 64)
    print(f"已生成 {len(entries)} 个项目 -> {output}")
    print(f"{'name':24s} {'stars':>6s}  {'size(MB)':>9s}  repository")
    for e, it in pairs:
        print(f"{e['name']:24s} {it.get('stargazers_count', 0):>6d}  "
              f"{it.get('size', 0) / 1024:>9.1f}  {it['full_name']}")
    print("-" * 64)
    print("下一步：人工审核文件内容，然后执行：")
    print(f"  .\\.venv\\Scripts\\python.exe -X utf8 scripts\\collect_projects.py "
          f"--config {output.relative_to(BASE_DIR) if output.is_relative_to(BASE_DIR) else output}")


if __name__ == "__main__":
    main()
