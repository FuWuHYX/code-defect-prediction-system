"""Embedding 文件缓存测试（纯文件 IO，不依赖网络 / CodeBERT）。

覆盖：
    1. 写入 → 读取往返一致，元数据完整
    2. 未命中返回 None
    3. 非法 commitHash 拒绝（防路径注入）
    4. 缓存文件损坏时返回 None（自动重算兜底）
    5. expected_dim 不一致时返回 None
    6. 缓存目录包含模型标识与语义文本版本
"""

import numpy as np
import pytest

from app.core.config import settings
from app.semantic import embedding_cache
from app.semantic.commit_text_builder import SEMANTIC_TEXT_VERSION

HASH_A = "a" * 40
HASH_B = "b" * 40


@pytest.fixture(autouse=True)
def isolated_embeddings_root(tmp_path, monkeypatch):
    root = tmp_path / "embeddings"
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(root))
    return root


def test_model_tag_and_cache_dir():
    assert embedding_cache.model_tag("microsoft/codebert-base") == "codebert-base"
    d = embedding_cache.cache_dir()
    assert "codebert-base_" + SEMANTIC_TEXT_VERSION in str(d).replace("\\", "/")


def test_save_and_load_roundtrip():
    vec = np.random.default_rng(0).normal(size=768).astype(np.float32)
    path = embedding_cache.save_embedding(HASH_A, vec, commit_id=7, truncated=True)

    assert path.exists()
    loaded = embedding_cache.load_embedding(HASH_A)
    assert loaded is not None
    assert loaded["dim"] == 768
    assert loaded["commit_id"] == 7
    assert loaded["truncated"] is True
    assert loaded["commit_hash"] == HASH_A
    np.testing.assert_allclose(loaded["vector"], vec, rtol=1e-6)


def test_miss_returns_none():
    assert embedding_cache.load_embedding(HASH_B) is None


def test_invalid_hash_rejected():
    with pytest.raises(embedding_cache.EmbeddingCacheError):
        embedding_cache.cache_path("../etc/passwd")
    assert embedding_cache.load_embedding("../etc/passwd") is None


def test_corrupted_cache_returns_none():
    vec = np.zeros(768, dtype=np.float32)
    path = embedding_cache.save_embedding(HASH_A, vec)
    path.write_bytes(b"not-a-real-npz-file")

    assert embedding_cache.load_embedding(HASH_A) is None


def test_dim_mismatch_returns_none():
    vec = np.zeros(768, dtype=np.float32)
    embedding_cache.save_embedding(HASH_A, vec)

    assert embedding_cache.load_embedding(HASH_A, expected_dim=512) is None
    assert embedding_cache.load_embedding(HASH_A, expected_dim=768) is not None
