"""CodeBERT 语义特征服务编排。

两条主链路：
    1. extract_embeddings：单/批量 Commit → 语义文本 → CodeBERT CLS 向量
       （文件缓存优先，未命中分批编码后回写，单 Commit 失败不拖垮批量）；
    2. train_semantic_model：与 XGBoost 实验【完全相同】的已标注 Commit、
       标签与 TIME_BASED / STRATIFIED_RANDOM 划分，仅把输入换成 768 维
       CodeBERT 语义向量，训练独立的 LogisticRegression Baseline，
       评估指标口径与 XGBoost 完全一致。

实验公平性保证：
    - 样本由 Spring Boot 基于同一套标签治理规则（label_source 非空）组装；
    - 划分复用 xgboost_trainer.split_dataset（同 test_size / random_state /
      commit_time 排序逻辑），绝不偷偷改变测试集；
    - 评估复用 model_evaluator.evaluate（Accuracy/Precision/Recall/F1/ROC/PR）。
"""

from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import List, Optional, Tuple

import numpy as np

from app.core.config import settings
from app.core.logger import get_logger
from app.model import model_evaluator, xgboost_trainer
from app.model.xgboost_trainer import DataSplitError
from app.schemas.model_schema import (
    SPLIT_STRATIFIED_RANDOM,
    SPLIT_TIME_BASED,
)
from app.schemas.semantic_schema import (
    SEMANTIC_FEATURE_GROUP,
    SEMANTIC_FEATURE_VERSION,
    SEMANTIC_FRAMEWORK,
    SemanticExtractResult,
    SemanticEmbeddingItem,
    SemanticTrainRequest,
    SemanticTrainResult,
    SemanticTrainSample,
)
from app.semantic import embedding_cache
from app.semantic.codebert_encoder import CodeBertLoadError, get_encoder
from app.semantic.commit_text_builder import (
    SemanticTextError,
    build_commit_text,
)

logger = get_logger(__name__)

# 语义模型产物目录（与 XGBoost 相同，文件为 pkl，已被 .gitignore 忽略）
MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


class SemanticServiceError(Exception):
    """语义服务失败（模型加载失败 / 文本构建失败 / 数据集不合法等）。"""


@dataclass
class _EmbeddingItem:
    commit_id: Optional[int]
    commit_hash: str
    status: str = "SUCCESS"
    vector: Optional[np.ndarray] = None
    dim: Optional[int] = None
    cached: bool = False
    truncated: bool = False
    changed_files: int = 0
    binary_files: int = 0
    text_chars: int = 0
    cache_path: Optional[str] = None
    error: Optional[str] = None


# ---------------------------------------------------------------
# 语义向量提取（缓存优先 + 批量编码）
# ---------------------------------------------------------------

def extract_embeddings(local_path: str,
                       refs: List[Tuple[Optional[int], str]],
                       batch_size: Optional[int] = None,
                       force_refresh: bool = False) -> List[_EmbeddingItem]:
    """批量解析 Commit 语义向量，返回顺序与 refs 严格一致。"""
    if not refs:
        return []

    try:
        encoder = get_encoder()
        dim = encoder.hidden_size  # 首次调用触发模型下载/加载
    except CodeBertLoadError as e:
        raise SemanticServiceError(str(e)) from e

    items: List[_EmbeddingItem] = []
    missing_idx: List[int] = []
    missing_texts: List[str] = []

    # 1. 缓存优先
    for commit_id, commit_hash in refs:
        item = _EmbeddingItem(commit_id=commit_id, commit_hash=commit_hash, dim=dim)
        if not force_refresh:
            cached = embedding_cache.load_embedding(
                commit_hash, expected_dim=dim
            )
            if cached is not None:
                item.vector = cached["vector"]
                item.cached = True
                item.truncated = cached.get("truncated", False)
                item.cache_path = cached.get("path")
                item.text_chars = -1  # 命中缓存不重复构建文本
        items.append(item)
        if item.vector is None:
            missing_idx.append(len(items) - 1)

    # 2. 未命中：先构建语义文本（单个失败隔离，不影响其它 Commit）
    pending: List[int] = []
    for idx in missing_idx:
        item = items[idx]
        try:
            semantic_text = build_commit_text(
                local_path, item.commit_hash,
                code_max_chars=settings.CODEBERT_MAX_LENGTH * 4,
            )
        except SemanticTextError as e:
            item.status = "FAILED"
            item.error = str(e)
            logger.warning("semantic text build failed commit=%s reason=%s",
                           item.commit_hash[:10], e)
            continue
        item.truncated = semantic_text.truncated
        item.changed_files = semantic_text.changed_files
        item.binary_files = semantic_text.binary_files
        item.text_chars = semantic_text.text_chars
        missing_texts.append(semantic_text.text)
        pending.append(idx)

    # 3. 批量编码（内部再按 batch_size 分批，避免一次性占满 GPU 显存 / 内存）
    if pending:
        logger.info("codebert embedding compute: commits=%d cached=%d force=%s",
                    len(pending), len(items) - len(missing_idx), force_refresh)
        try:
            matrix = encoder.encode(missing_texts, batch_size=batch_size)
        except CodeBertLoadError as e:
            raise SemanticServiceError(str(e)) from e

        if matrix.shape != (len(pending), dim):
            raise SemanticServiceError(
                f"语义向量维度异常：expect=({len(pending)}, {dim}) actual={matrix.shape}"
            )

        for local_i, idx in enumerate(pending):
            item = items[idx]
            vec = matrix[local_i]
            if not np.all(np.isfinite(vec)):
                item.status = "FAILED"
                item.error = "CodeBERT 输出包含 NaN/Infinity"
                continue
            item.vector = vec.astype(np.float32, copy=False)
            item.dim = dim
            try:
                path = embedding_cache.save_embedding(
                    item.commit_hash, item.vector,
                    commit_id=item.commit_id, truncated=item.truncated,
                )
                item.cache_path = str(path)
            except OSError as e:  # 缓存写入失败不阻断本次结果
                logger.warning("embedding cache write failed commit=%s reason=%s",
                               item.commit_hash[:10], e)

    return items


def build_extract_result(items: List[_EmbeddingItem],
                         batch_size: int) -> SemanticExtractResult:
    """内部条目 → API 结果结构（是否回传完整向量由 API 层决定）。"""
    encoder = get_encoder()
    success = [it for it in items if it.status == "SUCCESS"]
    return SemanticExtractResult(
        model=settings.CODEBERT_MODEL,
        device=encoder.device,
        embeddingDim=encoder.hidden_size,
        maxLength=settings.CODEBERT_MAX_LENGTH,
        batchSize=batch_size,
        total=len(items),
        success=len(success),
        cached=sum(1 for it in success if it.cached),
        computed=sum(1 for it in success if not it.cached),
        failed=sum(1 for it in items if it.status != "SUCCESS"),
        items=[],  # 由 API 层填充（控制是否回传向量）
    )


def to_api_item(item: _EmbeddingItem, include_embedding: bool) -> SemanticEmbeddingItem:
    return SemanticEmbeddingItem(
        commitId=item.commit_id,
        commitHash=item.commit_hash,
        status=item.status,
        dim=item.dim,
        cached=item.cached,
        truncated=item.truncated,
        changedFiles=item.changed_files,
        binaryFiles=item.binary_files,
        textChars=max(item.text_chars, 0),
        embedding=(item.vector.astype(float).tolist()
                   if include_embedding and item.vector is not None else None),
        cachePath=item.cache_path,
        error=item.error,
    )


# ---------------------------------------------------------------
# CodeBERT 语义 Baseline 训练
# ---------------------------------------------------------------

def train_semantic_model(request: SemanticTrainRequest) -> SemanticTrainResult:
    """使用 CodeBERT 语义向量训练独立的 LogisticRegression 二分类 Baseline。"""
    started = perf_counter()

    if request.split_method not in (SPLIT_TIME_BASED, SPLIT_STRATIFIED_RANDOM):
        raise SemanticServiceError(
            f"未知划分方式 {request.split_method}（可选 TIME_BASED/STRATIFIED_RANDOM）"
        )

    # 1. 样本校验（与 dataset_builder 口径一致：NULL/非法标签剔除）
    kept: List[SemanticTrainSample] = []
    dropped_null = 0
    for s in request.samples:
        if s.label not in (0, 1):
            dropped_null += 1
            continue
        kept.append(s)
    if not kept:
        raise SemanticServiceError("训练失败：有效标注样本不足（无已治理标签的 Commit）")
    if dropped_null:
        logger.warning("semantic train drops null/illegal label samples=%d", dropped_null)

    # 2. 语义向量解析（缓存优先）
    refs = [(s.commit_id, s.commit_hash) for s in kept]
    items = extract_embeddings(
        request.local_path, refs,
        batch_size=request.batch_size, force_refresh=request.force_refresh,
    )
    failures = [it for it in items if it.status != "SUCCESS"]
    if failures:
        first = failures[0]
        raise SemanticServiceError(
            f"语义特征提取失败，无法训练（共 {len(failures)} 个 Commit 失败）："
            f"{first.commit_hash[:10]} - {first.error}"
        )

    X = np.vstack([it.vector for it in items]).astype(np.float32)
    y = np.array([s.label for s in kept], dtype=np.int64)
    positive = int((y == 1).sum())
    negative = int((y == 0).sum())
    if positive == 0 or negative == 0:
        raise SemanticServiceError(
            f"训练失败：缺少正样本或负样本（positive={positive}, negative={negative}）"
        )

    # 3. 划分（与 XGBoost 完全相同的逻辑：TIME_BASED 按 commit_time 升序 80/20）
    times = None
    if request.split_method == SPLIT_TIME_BASED:
        times = np.array(
            [s.commit_time if s.commit_time is not None else np.nan for s in kept],
            dtype=np.float64,
        )
    try:
        X_train, X_test, y_train, y_test, actual_method = xgboost_trainer.split_dataset(
            X, y,
            test_size=request.test_size,
            random_state=request.random_state,
            method=request.split_method,
            times=times,
        )
    except DataSplitError as e:
        raise SemanticServiceError(str(e)) from e

    # 4. LogisticRegression（简单 / 稳定 / 可复现；StandardScaler 仅 fit 训练集）
    clf = _train_logistic(X_train, y_train, random_state=request.random_state)

    # 5. 评估（与 XGBoost 同一评估器、同一指标口径）
    metrics = model_evaluator.evaluate(clf, X_test, y_test)

    # 6. 保存模型 Pipeline（Scaler + LR 整体持久化，pkl 已在 .gitignore）
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    file_path = MODELS_DIR / f"{request.model_code}_{request.model_version}.pkl"
    import joblib

    joblib.dump(clf, str(file_path))
    logger.info("semantic model saved: %s", file_path)

    cached_count = sum(1 for it in items if it.cached)
    truncated_count = sum(1 for it in items if it.truncated)
    elapsed_ms = int((perf_counter() - started) * 1000)

    logger.info(
        "semantic model training finished: train=%d test=%d pos=%d neg=%d "
        "dim=%d cached=%d computed=%d truncated=%d elapsed_ms=%d",
        X_train.shape[0], X_test.shape[0], positive, negative,
        X.shape[1], cached_count, len(items) - cached_count,
        truncated_count, elapsed_ms,
    )

    return SemanticTrainResult(
        model_code=request.model_code,
        feature_version=SEMANTIC_FEATURE_VERSION,
        model_version=request.model_version,
        framework=SEMANTIC_FRAMEWORK,
        feature_group=SEMANTIC_FEATURE_GROUP,
        split_method=actual_method,
        total_samples=len(kept),
        train_samples=int(X_train.shape[0]),
        test_samples=int(X_test.shape[0]),
        positive_samples=positive,
        negative_samples=negative,
        metrics=metrics,
        model_file_path=str(file_path),
        feature_names=[f"codebert_cls_{i}" for i in range(X.shape[1])],
        train_time_ms=elapsed_ms,
        device=get_encoder().device,
        embedding_dim=X.shape[1],
        cached_count=cached_count,
        computed_count=len(items) - cached_count,
        truncated_count=truncated_count,
    )


def _train_logistic(X_train: np.ndarray, y_train: np.ndarray, random_state: int = 42):
    """训练 StandardScaler + LogisticRegression 管道。

    class_weight='balanced' 与 XGBoost scale_pos_weight 同样为缓解类别不平衡；
    正则化参数固定（C=1.0, L2），不做自动调参，保证可复现。
    """
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    pipeline = make_pipeline(
        StandardScaler(),
        # penalty 取 sklearn 默认 l2（1.8 起显式传 penalty='l2' 已弃用）
        LogisticRegression(
            C=1.0,
            class_weight="balanced",
            max_iter=1000,
            random_state=random_state,
        ),
    )
    pipeline.fit(X_train, y_train)
    logger.info(
        "logistic regression trained on codebert embeddings: train=%d dim=%d",
        X_train.shape[0], X_train.shape[1],
    )
    return pipeline
