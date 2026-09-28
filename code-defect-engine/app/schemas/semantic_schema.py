"""CodeBERT 语义特征阶段 Schema。

接口：
    POST /api/engine/semantic/extract   单/批量 Commit 语义向量提取（带文件缓存）
    POST /api/engine/semantic/train     CodeBERT Embedding → 语义 Baseline 训练

字段统一 camelCase（alias），Python 内部使用 snake_case。
"""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.model_schema import (
    DEFAULT_RANDOM_STATE,
    DEFAULT_TEST_SIZE,
    SPLIT_TIME_BASED,
    EvaluationMetrics,
)

# 语义 Baseline 固定模型标识（区别于预置占位模型 codebert_classifier，不改动占位行）
DEFAULT_SEMANTIC_MODEL_CODE = "codebert-semantic"
DEFAULT_SEMANTIC_MODEL_NAME = "CodeBERT Semantic Baseline"
# 语义特征版本：模型 + CLS 口径标识
SEMANTIC_FEATURE_VERSION = "codebert-base-cls"
SEMANTIC_FRAMEWORK = "CodeBERT + LogisticRegression"
SEMANTIC_FEATURE_GROUP = "SEMANTIC"
POOLING_STRATEGY = "CLS"


# ---------------------------------------------------------------
# /semantic/extract
# ---------------------------------------------------------------

class SemanticCommitRef(BaseModel):
    """待提取的 Commit 引用（Engine 直接读取本地 Git 仓库构建语义文本）。"""

    model_config = ConfigDict(populate_by_name=True)

    commit_id: Optional[int] = Field(default=None, alias="commitId")
    commit_hash: str = Field(..., min_length=1, alias="commitHash")


class SemanticExtractRequest(BaseModel):
    """语义向量提取请求：支持单 Commit（commits 长度 1）与批量。"""

    model_config = ConfigDict(populate_by_name=True)

    local_path: str = Field(..., min_length=1, alias="localPath")
    commits: List[SemanticCommitRef] = Field(..., min_length=1)
    batch_size: Optional[int] = Field(default=None, alias="batchSize", ge=1, le=128)
    # 强制重算并覆盖缓存（默认命中缓存直接读取）
    force_refresh: bool = Field(default=False, alias="forceRefresh")
    # 是否在响应中回传完整向量（768 维）；训练编排走 /semantic/train，无需回传
    include_embedding: bool = Field(default=True, alias="includeEmbedding")


class SemanticEmbeddingItem(BaseModel):
    """单个 Commit 的语义向量提取结果（失败时 status=FAILED 并带 error，不拖垮批量）。"""

    model_config = ConfigDict(populate_by_name=True)

    commit_id: Optional[int] = Field(default=None, alias="commitId")
    commit_hash: str = Field(..., alias="commitHash")
    status: str = "SUCCESS"
    dim: Optional[int] = None
    cached: bool = False
    truncated: bool = False
    changed_files: int = Field(default=0, alias="changedFiles")
    binary_files: int = Field(default=0, alias="binaryFiles")
    text_chars: int = Field(default=0, alias="textChars")
    embedding: Optional[List[float]] = None
    cache_path: Optional[str] = Field(default=None, alias="cachePath")
    error: Optional[str] = None


class SemanticExtractResult(BaseModel):
    """批量提取结果 data 节点。"""

    model_config = ConfigDict(populate_by_name=True)

    model: str
    device: str
    pooling: str = POOLING_STRATEGY
    embedding_dim: int = Field(alias="embeddingDim")
    max_length: int = Field(alias="maxLength")
    batch_size: int = Field(alias="batchSize")
    total: int = 0
    success: int = 0
    cached: int = 0
    computed: int = 0
    failed: int = 0
    items: List[SemanticEmbeddingItem] = Field(default_factory=list)


# ---------------------------------------------------------------
# /semantic/train
# ---------------------------------------------------------------

class SemanticTrainSample(BaseModel):
    """语义训练样本：Server 基于已治理标签（label_source 非空）组装。

    与 XGBoost 实验使用完全相同的 Commit / 标签 / 划分，保证实验公平性。
    """

    model_config = ConfigDict(populate_by_name=True)

    commit_id: Optional[int] = Field(default=None, alias="commitId")
    commit_hash: str = Field(..., min_length=1, alias="commitHash")
    # epoch 秒，仅用于 TIME_BASED 排序，绝不作为模型输入
    commit_time: Optional[float] = Field(default=None, alias="commitTime")
    label: Optional[int] = None


class SemanticTrainRequest(BaseModel):
    """CodeBERT 语义 Baseline 训练请求。"""

    model_config = ConfigDict(populate_by_name=True)

    model_code: str = Field(default=DEFAULT_SEMANTIC_MODEL_CODE, alias="modelCode")
    model_version: str = Field(default="v1", alias="modelVersion")
    test_size: float = Field(default=DEFAULT_TEST_SIZE, alias="testSize")
    random_state: int = Field(default=DEFAULT_RANDOM_STATE, alias="randomState")
    split_method: str = Field(default=SPLIT_TIME_BASED, alias="splitMethod")
    local_path: str = Field(..., min_length=1, alias="localPath")
    batch_size: Optional[int] = Field(default=None, alias="batchSize", ge=1, le=128)
    force_refresh: bool = Field(default=False, alias="forceRefresh")
    samples: List[SemanticTrainSample] = Field(default_factory=list)


class SemanticTrainResult(BaseModel):
    """训练结果，字段与 XGBoost ModelTrainResult 对齐，Server 可直接写 model_info。"""

    model_config = ConfigDict(populate_by_name=True)

    model_code: str = Field(default=DEFAULT_SEMANTIC_MODEL_CODE, alias="modelCode")
    feature_version: str = Field(default=SEMANTIC_FEATURE_VERSION, alias="featureVersion")
    model_version: str = Field(default="v1", alias="modelVersion")
    framework: str = SEMANTIC_FRAMEWORK
    feature_group: str = Field(default=SEMANTIC_FEATURE_GROUP, alias="featureGroup")
    split_method: str = Field(default=SPLIT_TIME_BASED, alias="splitMethod")

    total_samples: int = Field(default=0, alias="totalSamples")
    train_samples: int = Field(default=0, alias="trainSamples")
    test_samples: int = Field(default=0, alias="testSamples")
    positive_samples: int = Field(default=0, alias="positiveSamples")
    negative_samples: int = Field(default=0, alias="negativeSamples")

    metrics: EvaluationMetrics = Field(default_factory=EvaluationMetrics)
    model_file_path: Optional[str] = Field(default=None, alias="modelFilePath")
    feature_names: List[str] = Field(default_factory=list, alias="featureNames")
    train_time_ms: int = Field(default=0, alias="trainTimeMs")

    # 语义阶段附加信息
    model_name: str = Field(default=DEFAULT_SEMANTIC_MODEL_NAME, alias="modelName")
    device: str = "cpu"
    pooling: str = POOLING_STRATEGY
    embedding_dim: int = Field(default=768, alias="embeddingDim")
    cached_count: int = Field(default=0, alias="cachedCount")
    computed_count: int = Field(default=0, alias="computedCount")
    truncated_count: int = Field(default=0, alias="truncatedCount")
