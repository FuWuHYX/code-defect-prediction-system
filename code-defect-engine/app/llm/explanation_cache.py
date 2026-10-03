"""LLM 风险解释结果的落盘缓存。

同一 (commit, 模型, top_n, Prompt 版本) 的解释重复请求时直接命中缓存，
避免反复调用付费 LLM；缓存保存在 results/cache/llm_explanations/ 下，
单文件损坏按 miss 处理，refresh=1 时跳过读取并覆盖写回。

注意：缓存只缓存解释文本，不缓存预测本身——每次仍会执行本地 Fusion 推理，
模型切换（model_id 变化）或阈值/特征差异天然通过键隔离。
"""

import hashlib
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.config import BASE_DIR
from app.core.logger import get_logger
from app.llm.prompt_builder import SYSTEM_PROMPT
from app.schemas.llm_explain_schema import LlmExplainResponse

logger = get_logger(__name__)

CACHE_DIR = Path(os.getenv(
    "LLM_EXPLAIN_CACHE_DIR",
    str(BASE_DIR / "results" / "cache" / "llm_explanations"),
))
# 缓存格式版本：仅在缓存 payload 结构 / 解析口径变化时抬升。
# Prompt 文本变化无需手动升版本——system prompt 指纹已参与缓存键，
# 修改 Prompt 后旧缓存键自动失效，不会串用陈旧解释。
PROMPT_VERSION = "v1"
PROMPT_FINGERPRINT = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()[:8]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def cache_key(commit_id: int, model_id: int, top_n: int) -> str:
    raw = (f"{int(commit_id)}|{int(model_id)}|{int(top_n)}"
           f"|{PROMPT_VERSION}|{PROMPT_FINGERPRINT}")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _path(commit_id: int, model_id: int, top_n: int) -> Path:
    return CACHE_DIR / f"{cache_key(commit_id, model_id, top_n)}.json"


def load(commit_id: int, model_id: int,
         top_n: int) -> Optional[LlmExplainResponse]:
    path = _path(commit_id, model_id, top_n)
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        data = payload["data"]
        resp = LlmExplainResponse.model_validate(data)
        # 命中标记：缓存生成时间 + inferenceTimeMs 归零（没有真实调用）
        resp.cached = True
        resp.cached_at = payload.get("cachedAt")
        return resp
    except (OSError, json.JSONDecodeError, KeyError, ValueError) as e:
        logger.warning("llm explanation cache unreadable, rebuild: %s (%s)",
                       path, e)
        try:
            path.unlink()
        except OSError:
            pass
        return None


def save(resp: LlmExplainResponse, top_n: int) -> None:
    path = _path(resp.commit_id, resp.model_id, top_n)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.{uuid.uuid4().hex}.tmp")
    payload = {
        "cachedAt": _now(),
        "promptVersion": PROMPT_VERSION,
        "promptFingerprint": PROMPT_FINGERPRINT,
        "data": resp.model_dump(by_alias=False),
    }
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    tmp.replace(path)
