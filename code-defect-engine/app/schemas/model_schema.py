"""模型训练 Schema。

数据流（本阶段）：
    Spring Boot 查询 commit_info(已标注) + feature_data
        → 组装 TrainingSample 列表传给 Engine
        → Engine 完成数据清洗 / 划分 / XGBoost 训练 / 评估 / 模型保存
        → 返回 ModelTrainResult，由 Spring Boot 写入 model_info。

字段统一 camelCase（alias），Python 侧属性 snake_case。
严禁把 commitId / commitHash / authorName / commitTime 等标识信息
作为模型输入特征 —— TrainingSample 中 commitId 仅用于链路追踪，不进入 X。
"""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

# 训练特征名（与 feature_data 列一一对应，顺序即特征向量顺序）
FEATURE_NAMES: List[str] = [
    # 代码特征
    "la", "ld", "lt", "complexity", "method_count",
    # 变更行为特征
    "nf", "nd", "ns", "entropy", "nuc",
    "age", "ndev", "exp", "rexp", "sexp",
]

# 三组特征实验：同一数据/种子/划分下对比代码特征、变更行为特征与融合特征
FEATURE_GROUPS: dict = {
    "CODE": ["la", "ld", "lt", "complexity", "method_count"],
    "HISTORY": [
        "nf", "nd", "ns", "entropy", "nuc",
        "age", "ndev", "exp", "rexp", "sexp",
    ],
    "FUSION": FEATURE_NAMES,
}

# 数据划分方式：TIME_BASED（较早80%训练/较晚20%测试，正式实验默认，防未来泄漏）
#            / STRATIFIED_RANDOM（分层随机，保持类别比例）
SPLIT_TIME_BASED = "TIME_BASED"
SPLIT_STRATIFIED_RANDOM = "STRATIFIED_RANDOM"
SPLIT_METHODS = (SPLIT_TIME_BASED, SPLIT_STRATIFIED_RANDOM)

DEFAULT_MODEL_CODE = "xgboost-baseline"
DEFAULT_FEATURE_VERSION = "v1"
DEFAULT_TEST_SIZE = 0.2
DEFAULT_RANDOM_STATE = 42
DEFAULT_FEATURE_GROUP = "FUSION"
DEFAULT_SPLIT_METHOD = SPLIT_TIME_BASED


class TrainingSample(BaseModel):
    """单条训练样本：一条已标注 Commit 的 15 维特征。

    label 由 commit_info.defect_label 提供：0=正常 1=缺陷；
    label=None 的样本不应由 Spring Boot 传入（防御性再过滤）。
    """

    model_config = ConfigDict(populate_by_name=True, alias_generator=None)

    commit_id: Optional[int] = Field(default=None, alias="commitId")
    # commit_time（epoch 秒）仅用于 TIME_BASED 划分排序，绝不作为模型输入特征
    commit_time: Optional[float] = Field(default=None, alias="commitTime")
    # 防御性允许 null：defect_label IS NULL 的样本由 dataset_builder 剔除
    label: Optional[int]
    la: float = 0.0
    ld: float = 0.0
    lt: float = 0.0
    nf: int = 0
    nd: int = 0
    ns: int = 0
    entropy: float = 0.0
    nuc: int = 0
    age: float = 0.0
    ndev: int = 0
    exp: float = 0.0
    rexp: float = 0.0
    sexp: float = 0.0
    complexity: float = 0.0
    method_count: int = Field(default=0, alias="methodCount")

    def feature_vector(self) -> List[float]:
        """按 FEATURE_NAMES 固定顺序输出特征向量。"""
        return [float(getattr(self, name)) for name in FEATURE_NAMES]


class ModelTrainRequest(BaseModel):
    """训练请求。

    modelVersion 由 Spring Boot 依据 model_info 现有版本计算后传入
    （保证 uk_model_code_version 唯一），直接调用 Engine 时默认 v1。
    """

    model_config = ConfigDict(populate_by_name=True)

    model_code: str = Field(default=DEFAULT_MODEL_CODE, alias="modelCode")
    feature_version: str = Field(default=DEFAULT_FEATURE_VERSION, alias="featureVersion")
    model_version: str = Field(default="v1", alias="modelVersion")
    test_size: float = Field(default=DEFAULT_TEST_SIZE, alias="testSize")
    random_state: int = Field(default=DEFAULT_RANDOM_STATE, alias="randomState")
    feature_group: str = Field(default=DEFAULT_FEATURE_GROUP, alias="featureGroup")
    split_method: str = Field(default=DEFAULT_SPLIT_METHOD, alias="splitMethod")


class EvaluationMetrics(BaseModel):
    """测试集评估指标；无法计算时（如单一类别）对应字段为 null，不崩溃。"""

    model_config = ConfigDict(populate_by_name=True)

    accuracy: Optional[float] = None
    precision: Optional[float] = None
    recall: Optional[float] = None
    f1: Optional[float] = None
    roc_auc: Optional[float] = Field(default=None, alias="rocAuc")
    pr_auc: Optional[float] = Field(default=None, alias="prAuc")
    # 混淆矩阵 [[TN, FP], [FN, TP]]
    confusion_matrix: Optional[List[List[int]]] = Field(default=None, alias="confusionMatrix")
    # 指标缺失原因说明（例如测试集只有单一类别）
    metric_note: Optional[str] = Field(default=None, alias="metricNote")


class ModelTrainApiRequest(BaseModel):
    """Engine /models/train 完整请求体：训练参数 + Spring Boot 组装好的样本。"""

    model_config = ConfigDict(populate_by_name=True)

    model_code: str = Field(default=DEFAULT_MODEL_CODE, alias="modelCode")
    feature_version: str = Field(default=DEFAULT_FEATURE_VERSION, alias="featureVersion")
    model_version: str = Field(default="v1", alias="modelVersion")
    test_size: float = Field(default=DEFAULT_TEST_SIZE, alias="testSize")
    random_state: int = Field(default=DEFAULT_RANDOM_STATE, alias="randomState")
    feature_group: str = Field(default=DEFAULT_FEATURE_GROUP, alias="featureGroup")
    split_method: str = Field(default=DEFAULT_SPLIT_METHOD, alias="splitMethod")
    samples: List[TrainingSample] = Field(default_factory=list)

    def to_train_request(self) -> ModelTrainRequest:
        return ModelTrainRequest(
            model_code=self.model_code,
            feature_version=self.feature_version,
            model_version=self.model_version,
            test_size=self.test_size,
            random_state=self.random_state,
            feature_group=self.feature_group,
            split_method=self.split_method,
        )


class ModelTrainResult(BaseModel):
    """训练结果，Spring Boot 据此写 model_info。"""

    model_config = ConfigDict(populate_by_name=True)

    model_code: str = Field(default=DEFAULT_MODEL_CODE, alias="modelCode")
    feature_version: str = Field(default=DEFAULT_FEATURE_VERSION, alias="featureVersion")
    model_version: str = Field(default="v1", alias="modelVersion")
    framework: str = "XGBoost"
    feature_group: str = Field(default=DEFAULT_FEATURE_GROUP, alias="featureGroup")
    split_method: str = Field(default=DEFAULT_SPLIT_METHOD, alias="splitMethod")

    # 样本统计
    total_samples: int = Field(default=0, alias="totalSamples")
    train_samples: int = Field(default=0, alias="trainSamples")
    test_samples: int = Field(default=0, alias="testSamples")
    positive_samples: int = Field(default=0, alias="positiveSamples")
    negative_samples: int = Field(default=0, alias="negativeSamples")

    metrics: EvaluationMetrics = Field(default_factory=EvaluationMetrics)

    model_file_path: Optional[str] = Field(default=None, alias="modelFilePath")
    feature_names: List[str] = Field(default_factory=list, alias="featureNames")
    train_time_ms: int = Field(default=0, alias="trainTimeMs")
