"""Frozen CodeBERT CLS 向量缓存（Semantic Baseline 专用）。

与 Phase 1 在线语义缓存（codebert-base_v1，Phase1 文本口径）区分：
    - 本缓存命名空间固定为 codebert-base-cls-v1；
    - 输入文本与 Fine-tuning 完全一致（data/finetune/commit_dataset.json
      中的 [COMMIT][FILE][DIFF] 文本，含上下文行），缓存元数据记录
      text_sha1，文本口径一旦变化旧缓存自动失效；
    - 缓存键：{commit_id}_{commit_hash 前 8 位}.npz，至少包含
      commit_id / commit_hash / model / embedding_version / pooling。

复用既有 app.semantic.codebert_encoder.CodeBertEncoder 的编码逻辑
（CLS、分批、inference_mode），不实现第二套提取；加载后冻结全部参数。
"""

import hashlib
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import List, Optional, Tuple

import numpy as np

from app.core.config import settings
from app.core.logger import get_logger
from app.finetune.finetune_config import (
    CODEBERT_LOCAL_DIR,
    SEMANTIC_DIM,
    SEMANTIC_EMBEDDING_VERSION,
    SEMANTIC_POOLING,
)

logger = get_logger(__name__)


@dataclass
class EmbeddingBuildStats:
    total: int = 0
    cache_hit: int = 0
    cache_miss: int = 0
    generated: int = 0
    failed: int = 0
    corrupt_rebuilt: int = 0
    elapsed_time: float = 0.0
    failures: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "total": self.total,
            "cache_hit": self.cache_hit,
            "cache_miss": self.cache_miss,
            "generated": self.generated,
            "failed": self.failed,
            "corrupt_rebuilt": self.corrupt_rebuilt,
            "elapsed_time": round(self.elapsed_time, 3),
        }


def cache_root() -> Path:
    return Path(settings.EMBEDDINGS_DIR) / SEMANTIC_EMBEDDING_VERSION


def cache_file(commit_id: int, commit_hash: str) -> Path:
    h = (commit_hash or "").strip().lower()
    return cache_root() / f"{int(commit_id)}_{h[:8]}.npz"


def text_sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def load_valid_embedding(sample, expected_dim: int = SEMANTIC_DIM) -> Optional[np.ndarray]:
    """命中且合法 → float32 向量；不存在 / 损坏 / 维度或文本不一致 → None。

    判定为损坏（文件存在但不可读 / 维度错 / NaN）时删除坏文件，
    交由调用方重新生成。
    """
    path = cache_file(sample.commit_id, sample.commit_hash)
    if not path.exists():
        return None
    digest = text_sha1(sample.text)
    try:
        with np.load(path, allow_pickle=False) as data:
            vector = np.asarray(data["vector"], dtype=np.float32).reshape(-1)
            dim = int(data["dim"].item())
            cid = int(data["commit_id"].item())
            chash = str(data["commit_hash"].item())
            saved_digest = str(data["text_sha1"].item())
            valid = (
                dim == expected_dim
                and vector.shape[0] == expected_dim
                and cid == int(sample.commit_id)
                and chash == sample.commit_hash.strip().lower()
                and saved_digest == digest
                and np.all(np.isfinite(vector))
            )
            if not valid:
                logger.warning("invalid embedding cache, rebuilding: %s", path)
                path.unlink(missing_ok=True)
                return None
            return vector
    except (OSError, KeyError, ValueError) as e:
        logger.warning("corrupt embedding cache, rebuilding: %s reason=%s", path, e)
        path.unlink(missing_ok=True)
        return None


def save_embedding(sample, vector: np.ndarray) -> Path:
    path = cache_file(sample.commit_id, sample.commit_hash)
    path.parent.mkdir(parents=True, exist_ok=True)
    vec = np.asarray(vector, dtype=np.float32).reshape(-1)
    tmp = path.with_name(f".{path.stem}.tmp.npz")
    np.savez(
        tmp,
        vector=vec,
        dim=np.int64(vec.shape[0]),
        commit_id=np.int64(sample.commit_id),
        commit_hash=np.array(sample.commit_hash.strip().lower()),
        model=np.array("microsoft/codebert-base"),
        embedding_version=np.array(SEMANTIC_EMBEDDING_VERSION),
        pooling=np.array(SEMANTIC_POOLING),
        text_sha1=np.array(text_sha1(sample.text)),
        created_at=np.array(datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    tmp.replace(path)
    return path


def freeze_encoder(encoder) -> None:
    """将 CodeBertEncoder 的主干置为 eval 并冻结全部参数（无 backward/优化器）。"""
    model = encoder._model
    model.eval()
    for param in model.parameters():
        param.requires_grad_(False)


def build_frozen_encoder(model_dir=CODEBERT_LOCAL_DIR, max_length=None):
    """复用 CodeBertEncoder（同一 CLS 编码逻辑）加载本地权重并完全冻结。

    显式指向本地模型目录 + 严格离线；加载后 eval() 且 requires_grad=False，
    冻结编码器只做前向，不存在 backward / optimizer / fine-tuning。
    """
    from app.semantic.codebert_encoder import CodeBertEncoder

    encoder = CodeBertEncoder(
        model_name=str(model_dir),
        cache_dir=settings.CODEBERT_CACHE_DIR,
        max_length=int(max_length or settings.CODEBERT_MAX_LENGTH),
    )
    encoder._ensure_loaded()
    freeze_encoder(encoder)
    logger.info(
        "frozen CodeBERT encoder ready: dir=%s dim=%d pooling=%s trainable_params=0",
        model_dir, encoder.hidden_size, SEMANTIC_POOLING,
    )
    return encoder


# 进程级共享编码器：在线预测对未命中缓存的 Commit 需要即时编码，
# CodeBERT 全量加载数秒~数十秒，必须复用而不是随请求重建。
_shared_encoder = None
_shared_encoder_lock = threading.Lock()


def get_shared_frozen_encoder():
    """惰性加载一次冻结 CodeBERT 编码器并在进程内复用（双重检查加锁）。

    已 eval + 全参冻结，仅做前向推理，多线程并发调用安全；
    训练/测试通过 encoder= 显式注入的路径不受影响。
    """
    global _shared_encoder
    if _shared_encoder is None:
        with _shared_encoder_lock:
            if _shared_encoder is None:
                _shared_encoder = build_frozen_encoder()
    return _shared_encoder


def get_or_generate_embeddings(
    samples,
    encoder=None,
    batch_size: Optional[int] = None,
    expected_dim: int = SEMANTIC_DIM,
) -> Tuple[np.ndarray, EmbeddingBuildStats]:
    """缓存优先解析全部样本的 768 维向量；未命中走冻结编码器 GPU 批量提取。

    返回顺序与 samples 严格一致；单个失败抛错由调用方决定（实验不允许静默丢样本）。
    """
    started = perf_counter()
    stats = EmbeddingBuildStats(total=len(samples))
    vectors: List[Optional[np.ndarray]] = [None] * len(samples)
    miss_idx: List[int] = []

    for i, sample in enumerate(samples):
        cached = load_valid_embedding(sample, expected_dim=expected_dim)
        if cached is not None:
            vectors[i] = cached
            stats.cache_hit += 1
        else:
            miss_idx.append(i)
            stats.cache_miss += 1

    if miss_idx:
        if encoder is None:
            encoder = get_shared_frozen_encoder()
        miss_texts = [samples[i].text for i in miss_idx]
        logger.info("frozen embedding compute: miss=%d hit=%d", len(miss_idx), stats.cache_hit)
        matrix = encoder.encode(miss_texts, batch_size=batch_size)
        if matrix.shape != (len(miss_idx), expected_dim):
            raise RuntimeError(
                f"冻结向量维度异常：expect=({len(miss_idx)}, {expected_dim}) "
                f"actual={matrix.shape}"
            )
        for local_i, idx in enumerate(miss_idx):
            sample = samples[idx]
            vec = matrix[local_i].astype(np.float32, copy=False)
            if not np.all(np.isfinite(vec)):
                stats.failed += 1
                stats.failures.append(
                    f"commit_id={sample.commit_id} 向量包含 NaN/Inf"
                )
                continue
            try:
                save_embedding(sample, vec)
            except OSError as e:
                stats.failed += 1
                stats.failures.append(f"commit_id={sample.commit_id} 缓存写入失败: {e}")
                continue
            vectors[idx] = vec
            stats.generated += 1

    stats.elapsed_time = perf_counter() - started
    if stats.failed:
        raise RuntimeError(
            f"{stats.failed} 个样本 embedding 生成失败：{stats.failures[:3]}"
        )
    X = np.vstack(vectors).astype(np.float32)
    logger.info("embeddings ready: %s", stats.as_dict())
    return X, stats
