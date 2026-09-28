"""CodeBERT Embedding 文件缓存。

缓存标识（需求口径：commitHash + modelVersion）：
    {EMBEDDINGS_DIR}/{模型标识}_{语义文本版本}/{commitHash}.npz

- 模型标识：CODEBERT_MODEL 最后一段（microsoft/codebert-base → codebert-base）；
- 语义文本版本 SEMANTIC_TEXT_VERSION：文本构建口径变化时递增，旧缓存自动作废；
- 每个 Commit 一个 npz：768 维 float32 向量 + 元数据，单文件约 3KB。

缓存命中直接读取，避免每次训练重复运行 CodeBERT；
文件损坏时返回 None（调用方自动重算），绝不因缓存问题中断流程。
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np

from app.core.config import settings
from app.core.logger import get_logger
from app.semantic.commit_text_builder import SEMANTIC_TEXT_VERSION

logger = get_logger(__name__)

# Commit Hash 只允许十六进制（防御脏数据拼路径）
_HASH_PATTERN = re.compile(r"^[A-Fa-f0-9]{7,64}$")
# 目录名安全字符
_TAG_PATTERN = re.compile(r"[^A-Za-z0-9._-]+")


class EmbeddingCacheError(RuntimeError):
    """缓存读写发生不可恢复错误。"""


def model_tag(model_name: Optional[str] = None) -> str:
    """模型名 → 文件系统安全的模型标识，例如 microsoft/codebert-base → codebert-base。"""
    name = (model_name or settings.CODEBERT_MODEL).strip().rstrip("/")
    tag = name.split("/")[-1].lower() or "model"
    return _TAG_PATTERN.sub("-", tag)


def cache_dir(model_name: Optional[str] = None,
              text_version: str = SEMANTIC_TEXT_VERSION) -> Path:
    """当前模型 + 文本版本对应的缓存目录。"""
    return Path(settings.EMBEDDINGS_DIR) / f"{model_tag(model_name)}_{text_version}"


def cache_path(commit_hash: str, model_name: Optional[str] = None,
               text_version: str = SEMANTIC_TEXT_VERSION) -> Path:
    """单个 Commit 的缓存文件路径（同时做 Hash 合法性校验，防路径注入）。"""
    h = (commit_hash or "").strip().lower()
    if not _HASH_PATTERN.fullmatch(h):
        raise EmbeddingCacheError(f"非法的 commitHash：{commit_hash!r}")
    return cache_dir(model_name, text_version) / f"{h}.npz"


def save_embedding(commit_hash: str, vector: np.ndarray, *,
                   model_name: Optional[str] = None,
                   text_version: str = SEMANTIC_TEXT_VERSION,
                   commit_id: Optional[int] = None,
                   truncated: bool = False) -> Path:
    """写入一条 Embedding 缓存（原子替换，避免半截文件）。"""
    path = cache_path(commit_hash, model_name, text_version)
    path.parent.mkdir(parents=True, exist_ok=True)

    vec = np.asarray(vector, dtype=np.float32).reshape(-1)
    # 注意：np.savez 对不以 .npz 结尾的文件名会自动补后缀，因此临时文件也以 .npz 结尾
    tmp = path.with_name(f".{path.stem}.tmp.npz")
    np.savez(
        tmp,
        vector=vec,
        dim=np.int64(vec.shape[0]),
        commit_hash=np.array(commit_hash.strip().lower()),
        model=np.array(model_name or settings.CODEBERT_MODEL),
        text_version=np.array(text_version),
        commit_id=np.int64(commit_id if commit_id is not None else -1),
        truncated=np.bool_(truncated),
        created_at=np.array(datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    tmp.replace(path)
    logger.debug("embedding cached: %s dim=%d file=%s", commit_hash[:10], vec.shape[0], path)
    return path


def load_embedding(commit_hash: str, *, model_name: Optional[str] = None,
                   text_version: str = SEMANTIC_TEXT_VERSION,
                   expected_dim: Optional[int] = None) -> Optional[dict]:
    """读取缓存；不存在 / 损坏 / 维度不符时返回 None（调用方据此重算）。"""
    try:
        path = cache_path(commit_hash, model_name, text_version)
    except EmbeddingCacheError:
        return None
    if not path.exists():
        return None
    try:
        with np.load(path, allow_pickle=False) as data:
            vector = np.asarray(data["vector"], dtype=np.float32).reshape(-1)
            dim = int(data["dim"].item())
            if vector.shape[0] != dim:
                logger.warning("embedding cache dim mismatch, will recompute: %s", path)
                return None
            if expected_dim is not None and dim != expected_dim:
                logger.warning("embedding cache dim=%s != expected=%s, will recompute: %s",
                               dim, expected_dim, path)
                return None
            if not np.all(np.isfinite(vector)):
                logger.warning("embedding cache contains NaN/Inf, will recompute: %s", path)
                return None
            cid = int(data["commit_id"].item())
            return {
                "vector": vector,
                "dim": dim,
                "commit_hash": str(data["commit_hash"].item()),
                "model": str(data["model"].item()),
                "text_version": str(data["text_version"].item()),
                "commit_id": cid if cid >= 0 else None,
                "truncated": bool(data["truncated"].item()),
                "created_at": str(data["created_at"].item()),
                "path": str(path),
            }
    except (OSError, KeyError, ValueError) as e:
        logger.warning("embedding cache unreadable, will recompute: %s reason=%s", path, e)
        return None
