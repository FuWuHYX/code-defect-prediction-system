"""语义服务与 /semantic 接口测试（Fake Encoder，不加载真实 CodeBERT / 不依赖网络）。

覆盖：
    1. extract 首次计算并写缓存 → 二次调用全部命中缓存（encoder.encode 只执行一次）
    2. 单个 Commit 文本构建失败时隔离为 FAILED，不拖垮批量
    3. train TIME_BASED 端到端：可分向量 → LR 训练 → 指标完整 → pkl 落盘可加载预测
    4. /semantic/extract HTTP 链路：camelCase JSON、includeEmbedding=false 不回传向量
"""

import hashlib

import joblib
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.semantic import semantic_service
from app.semantic.commit_text_builder import CommitSemanticText, SemanticTextError
from main import app

DIM = 32


# ------------------------------------------------------------------
# Fake CodeBERT：按文本里的 label 标记生成【线性可分】的确定性向量
# ------------------------------------------------------------------

class FakeEncoder:
    def __init__(self):
        self.device = "cpu"
        self.hidden_size = DIM
        self.encode_calls = 0

    def encode(self, texts, batch_size=None):
        self.encode_calls += 1
        rows = []
        for text in texts:
            label = int(text.split("|", 1)[0].split("=")[1])
            seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
            rng = np.random.default_rng(seed)
            center = np.ones(DIM, dtype=np.float32) * (3.0 if label == 1 else -3.0)
            noise = rng.normal(scale=0.05, size=DIM).astype(np.float32)
            rows.append(center + noise)
        return np.vstack(rows).astype(np.float32)


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDINGS_DIR", str(tmp_path / "embeddings"))
    monkeypatch.setattr(semantic_service, "MODELS_DIR", tmp_path / "models")
    fake = FakeEncoder()
    monkeypatch.setattr(semantic_service, "get_encoder", lambda: fake)
    return fake


def _fake_text_factory(label_map):
    """label_map: {hash: label}，生成带 label 标记的假语义文本。"""

    def _build(local_path, commit_hash, code_max_chars=None):
        if commit_hash not in label_map:
            raise SemanticTextError(f"模拟文本构建失败：{commit_hash[:8]}")
        label = label_map[commit_hash]
        return CommitSemanticText(
            commit_hash=commit_hash,
            text=f"label={label}|fix bug in service {commit_hash[:8]}",
            truncated=False,
            changed_files=2,
            binary_files=0,
            text_chars=120,
        )

    return _build


def _hash(i: int) -> str:
    return f"{i:040x}"


# ------------------------------------------------------------------
# 1. extract：计算 → 缓存 → 二次命中
# ------------------------------------------------------------------

def test_extract_compute_then_cache(monkeypatch):
    fake = semantic_service.get_encoder()
    label_map = {_hash(1): 1, _hash(2): 0}
    monkeypatch.setattr(semantic_service, "build_commit_text", _fake_text_factory(label_map))

    refs = [(101, _hash(1)), (102, _hash(2))]
    first = semantic_service.extract_embeddings("./repositories/demo", refs, batch_size=8)

    assert [it.status for it in first] == ["SUCCESS", "SUCCESS"]
    assert all(it.cached is False and it.vector is not None for it in first)
    assert all(it.vector.shape == (DIM,) for it in first)
    assert all(it.cache_path is not None for it in first)
    assert fake.encode_calls == 1

    # 第二次：全部命中缓存，encoder 不再被调用
    second = semantic_service.extract_embeddings("./repositories/demo", refs, batch_size=8)
    assert all(it.cached for it in second)
    assert all(it.status == "SUCCESS" for it in second)
    np.testing.assert_allclose(second[0].vector, first[0].vector, rtol=1e-6)
    assert fake.encode_calls == 1


# ------------------------------------------------------------------
# 2. 单 Commit 失败隔离
# ------------------------------------------------------------------

def test_extract_failure_isolated(monkeypatch):
    label_map = {_hash(1): 1}  # _hash(9) 不在表中 → builder 抛错
    monkeypatch.setattr(semantic_service, "build_commit_text", _fake_text_factory(label_map))

    items = semantic_service.extract_embeddings(
        "./repositories/demo", [(1, _hash(1)), (9, _hash(9))], batch_size=8
    )

    assert items[0].status == "SUCCESS" and items[0].vector is not None
    assert items[1].status == "FAILED"
    assert items[1].vector is None
    assert "模拟文本构建失败" in (items[1].error or "")


# ------------------------------------------------------------------
# 3. train TIME_BASED 端到端
# ------------------------------------------------------------------

def test_train_time_based_end_to_end(monkeypatch):
    n = 30
    # 按时间交错排布正负样本，保证 TIME_BASED 切出的最后 20% 测试集两类都有
    samples = []
    label_map = {}
    for i in range(n):
        h = _hash(i + 1)
        label = i % 2
        label_map[h] = label
        samples.append({"commitId": i + 1, "commitHash": h,
                        "commitTime": 1_700_000_000 + i * 3600, "label": label})
    monkeypatch.setattr(semantic_service, "build_commit_text", _fake_text_factory(label_map))

    from app.schemas.semantic_schema import SemanticTrainRequest

    request = SemanticTrainRequest(
        modelCode="codebert-semantic",
        modelVersion="v-test",
        testSize=0.2,
        randomState=42,
        splitMethod="TIME_BASED",
        localPath="./repositories/demo",
        batchSize=8,
        samples=samples,
    )

    result = semantic_service.train_semantic_model(request)

    assert result.total_samples == n
    assert result.train_samples == 24 and result.test_samples == 6
    assert result.positive_samples == 15 and result.negative_samples == 15
    assert result.embedding_dim == DIM
    assert result.computed_count == n and result.cached_count == 0
    assert result.split_method == "TIME_BASED"
    # 线性可分数据，指标应完整且 F1=1
    metrics = result.metrics
    for key in ("accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc"):
        assert getattr(metrics, key) is not None
    assert metrics.f1 == pytest.approx(1.0, abs=1e-6)

    # pkl 落盘且可重新加载预测
    pkl_path = result.model_file_path
    assert pkl_path.endswith("codebert-semantic_v-test.pkl")
    pipeline = joblib.load(pkl_path)
    pred = pipeline.predict(np.zeros((1, DIM), dtype=np.float32))
    assert pred[0] in (0, 1)

    # 再训练一次：全部走缓存
    request2 = SemanticTrainRequest(
        modelCode="codebert-semantic", modelVersion="v-test2",
        testSize=0.2, randomState=42, splitMethod="TIME_BASED",
        localPath="./repositories/demo", samples=samples,
    )
    result2 = semantic_service.train_semantic_model(request2)
    assert result2.cached_count == n and result2.computed_count == 0


# ------------------------------------------------------------------
# 4. HTTP /semantic/extract 链路（camelCase + 不回传向量）
# ------------------------------------------------------------------

def test_extract_api_camel_case(monkeypatch):
    label_map = {_hash(1): 1}
    monkeypatch.setattr(semantic_service, "build_commit_text", _fake_text_factory(label_map))

    client = TestClient(app)
    resp = client.post(
        "/api/engine/semantic/extract",
        json={
            "localPath": "./repositories/demo",
            "batchSize": 4,
            "includeEmbedding": False,
            "commits": [{"commitId": 1, "commitHash": _hash(1)}],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    data = body["data"]
    assert data["embeddingDim"] == DIM
    assert data["pooling"] == "CLS"
    assert data["total"] == 1 and data["success"] == 1 and data["computed"] == 1
    item = data["items"][0]
    assert item["status"] == "SUCCESS" and item["embedding"] is None
    assert item["changedFiles"] == 2 and item["commitHash"] == _hash(1)
