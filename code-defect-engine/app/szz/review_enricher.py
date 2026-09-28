"""SZZ 人工审核 LLM 辅助解释器（Label Review Assistant）。

定位（严格约束）：
    - LLM 只做【辅助解释】：为什么 SZZ 判定可疑 / fix 内容 / inducing diff /
      blame 证据 / 可能缺陷类型；
    - LLM 绝不决定标签，绝不写数据库；review_result 仍由人工填写
      （ACCEPT / REJECT / UNCERTAIN）；
    - 已有人工审核结果（review_result 非空）的行原样保留，不重写。

输入：results/szz/<project_key>/review.csv + evidence.csv
输出：<同目录>/review_enriched.csv（在原字段上追加 llm_summary / suggested_reason，
      并补充 project 列），可直接交给扩展后的 import_szz_review.py 使用。
"""

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from app.core.logger import get_logger

logger = get_logger(__name__)

# review_enriched.csv 的字段顺序（保持 review.csv 原字段 + 新增列）
ENRICHED_FIELDS = [
    "project",
    "inducing_commit_id", "commit_hash", "commit_time", "commit_message",
    "fix_commit", "evidence_count", "affected_files", "confidence",
    "evidence", "llm_summary", "suggested_reason",
    "current_defect_label", "current_label_source", "suggested_label",
    "review_result", "review_note",
]

MAX_EVIDENCE_LINES = int(__import__("os").getenv("REVIEW_MAX_EVIDENCE_LINES", "8"))
MAX_DIFF_CHARS = int(__import__("os").getenv("REVIEW_MAX_DIFF_CHARS", "4000"))


@dataclass
class EnrichStats:
    total_rows: int = 0
    already_reviewed: int = 0
    enriched: int = 0
    llm_failed: int = 0
    errors: List[str] = field(default_factory=list)


def load_evidence_map(evidence_csv: Path) -> Dict[str, List[dict]]:
    """按 inducing commit hash 聚合 evidence.csv 行。"""
    if not Path(evidence_csv).exists():
        return {}
    grouped: Dict[str, List[dict]] = {}
    with open(evidence_csv, "r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            grouped.setdefault(row.get("inducing_commit_hash", ""), []).append(row)
    return grouped


def _evidence_text(rows: List[dict], max_lines: int = MAX_EVIDENCE_LINES) -> str:
    parts = []
    for ev in rows[:max_lines]:
        parts.append(
            f"- {ev.get('file_path', '')}:{ev.get('line_number_parent', '')} "
            f"被删除行: {str(ev.get('line_content', ''))[:120]} "
            f"[{ev.get('confidence', '')}/{ev.get('reason', '')}]"
        )
    if len(rows) > max_lines:
        parts.append(f"- ...（其余 {len(rows) - max_lines} 条证据略）")
    return "\n".join(parts)


def _inducing_diff_summary(repo_dir: str, commit_hash: str,
                           max_chars: int = MAX_DIFF_CHARS) -> str:
    """inducing commit 的紧凑 diff 摘要（LLM 输入用，绝不进入数据库）。"""
    from app.git.diff_parser import parse_commit_diff

    try:
        result = parse_commit_diff(repo_dir, commit_hash)
    except Exception as e:  # noqa: BLE001 - diff 缺失不阻断审核辅助
        return f"(diff 不可用: {e})"
    parts = []
    used = 0
    for f in result.files:
        head = (f.diff_text or "").splitlines()[:12]
        block = f"--- {f.new_file_path or f.old_file_path}\n" + "\n".join(head)
        if used + len(block) > max_chars:
            parts.append("...(diff 截断)")
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)


def build_prompt(*, commit_message: str, fix_messages: List[str],
                 confidence: str, evidence: str, diff_summary: str) -> List[dict]:
    """构造审核辅助 prompt；LLM 仅输出 JSON（llm_summary / suggested_reason）。"""
    system = (
        "你是代码缺陷标注审核助手。SZZ 算法把一个历史提交标记为“疑似缺陷引入提交”。"
        "你的任务是根据证据辅助人工理解，而不是下结论。"
        "只输出 JSON：{\"llm_summary\": \"3-5句中文解释\", "
        "\"suggested_reason\": \"可能的缺陷类型/疑点，短语\"}。"
        "禁止给 ACCEPT/REJECT 结论。"
    )
    user = (
        f"【被标记提交】{commit_message[:300]}\n"
        f"【SZZ 置信度】{confidence}\n"
        f"【后来修复它的 fix 提交】\n" +
        "".join(f"- {m[:150]}\n" for m in fix_messages[:5]) +
        f"【删除行 blame 证据】\n{evidence}\n"
        f"【该提交 diff 摘要】\n{diff_summary[:MAX_DIFF_CHARS]}\n"
        "请输出 JSON 解释。"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _parse_llm_json(content: str) -> tuple:
    """从 LLM 返回文本中提取 (llm_summary, suggested_reason)；失败返回空串。"""
    try:
        start = content.find("{")
        end = content.rfind("}")
        if start < 0 or end <= start:
            return "", ""
        data = json.loads(content[start:end + 1])
        return (
            str(data.get("llm_summary", "")).strip()[:1000],
            str(data.get("suggested_reason", "")).strip()[:300],
        )
    except (ValueError, AttributeError):
        return "", ""


def enrich_review_file(
    *,
    review_csv: Path,
    evidence_csv: Path,
    project_key: str,
    repo_dir: Optional[str],
    llm_generate=None,
    output_csv: Optional[Path] = None,
) -> tuple:
    """对单个 review.csv 做 LLM 辅助解释，写 review_enriched.csv。

    llm_generate: Optional[Callable[[List[dict]], str]] —— 注入 LLM 调用，
    传 None 或调用失败时 llm_summary 留空（审核仍可人工进行）。
    返回 (rows, EnrichStats)。
    """
    stats = EnrichStats()
    evidence_map = load_evidence_map(evidence_csv)
    output_csv = Path(output_csv or (Path(review_csv).parent / "review_enriched.csv"))

    with open(review_csv, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    stats.total_rows = len(rows)

    out_rows: List[dict] = []
    for row in rows:
        review_result = (row.get("review_result") or "").strip()
        if review_result:
            stats.already_reviewed += 1
        commit_hash = row.get("commit_hash", "")
        evidence_rows = evidence_map.get(commit_hash, [])
        evidence = _evidence_text(evidence_rows)

        fix_messages: List[str] = []
        fix_hashes = (row.get("fix_commit_hashes") or "").split(";")
        if repo_dir:
            from git import Repo
            try:
                repo = Repo(repo_dir, search_parent_directories=False)
                fix_messages = [
                    (repo.commit(h.strip()).message or "").strip().splitlines()[0][:150]
                    for h in fix_hashes if h.strip()
                ]
                repo.close()
            except Exception as e:  # noqa: BLE001
                stats.errors.append(f"fix message lookup {commit_hash}: {e}")

        llm_summary, suggested_reason = "", ""
        if not review_result and llm_generate is not None:
            diff_summary = ""
            if repo_dir:
                diff_summary = _inducing_diff_summary(repo_dir, commit_hash)
            messages = build_prompt(
                commit_message=row.get("commit_message", ""),
                fix_messages=fix_messages,
                confidence=row.get("confidence", ""),
                evidence=evidence,
                diff_summary=diff_summary,
            )
            try:
                content = llm_generate(messages)
                llm_summary, suggested_reason = _parse_llm_json(content)
                if not llm_summary:
                    stats.llm_failed += 1
                    stats.errors.append(f"llm json parse failed: {commit_hash}")
                else:
                    stats.enriched += 1
            except Exception as e:  # noqa: BLE001 - LLM 失败绝不阻断审核流程
                stats.llm_failed += 1
                suggested_reason = "LLM_UNAVAILABLE"
                stats.errors.append(f"llm failed {commit_hash}: {e}")

        out_rows.append({
            "project": project_key,
            "inducing_commit_id": row.get("inducing_commit_id", ""),
            "commit_hash": commit_hash,
            "commit_time": row.get("commit_time", ""),
            "commit_message": row.get("commit_message", ""),
            "fix_commit": ";".join(h.strip() for h in fix_hashes if h.strip()),
            "evidence_count": row.get("evidence_count", ""),
            "affected_files": row.get("affected_files", ""),
            "confidence": row.get("confidence", ""),
            "evidence": evidence,
            "llm_summary": llm_summary,
            "suggested_reason": suggested_reason,
            "current_defect_label": row.get("current_defect_label", ""),
            "current_label_source": row.get("current_label_source", ""),
            "suggested_label": row.get("suggested_label", ""),
            # 保留既有人工结果；未审核行仍留空，等待人工填写
            "review_result": review_result,
            "review_note": row.get("review_note", ""),
        })

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(output_csv, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=ENRICHED_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(out_rows)

    logger.info(
        "review enriched: %s total=%d reviewed=%d llm_ok=%d llm_failed=%d -> %s",
        project_key, stats.total_rows, stats.already_reviewed,
        stats.enriched, stats.llm_failed, output_csv,
    )
    return out_rows, stats
