"""实验结果导出 Schema。

Spring Boot 三组对比实验完成后，把本次实验的
标签统计 / 数据集统计 / 划分策略 / 各模型指标
组装成 payload 传给 Engine，落盘为 results/ 下的 JSON 与 CSV。
字段统一 camelCase（alias），Python 侧属性 snake_case。
"""

from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class LabelStatistics(BaseModel):
    """commit_info 标签治理统计（与 /api/labels/stats 口径一致）。"""

    model_config = ConfigDict(populate_by_name=True)

    total: int = 0
    labeled: int = 0
    unlabeled: int = 0
    positive: int = 0
    negative: int = 0
    # defect_label 非空但 label_source 为空的临时测试标签数（不参与训练）
    temporary: int = 0
    # label_source 分布：MANUAL / DATASET / SZZ / 其他
    by_source: Dict[str, int] = Field(default_factory=dict, alias="bySource")


class DatasetStatistics(BaseModel):
    """实际参与训练的数据集统计（已过滤 NULL 标签与临时标签）。"""

    model_config = ConfigDict(populate_by_name=True)

    samples: int = 0
    positive: int = 0
    negative: int = 0
    positive_ratio: Optional[float] = Field(default=None, alias="positiveRatio")
    feature_version: str = Field(default="v1", alias="featureVersion")


class SplitStrategy(BaseModel):
    """数据划分方式；trainSize/testSize 为划分后的样本条数。"""

    model_config = ConfigDict(populate_by_name=True)

    method: str = "TIME_BASED"
    description: str = ""
    train_size: int = Field(default=0, alias="trainSize")
    test_size: int = Field(default=0, alias="testSize")


class ExportMetrics(BaseModel):
    """单模型测试集评估指标；无法计算时为 null。"""

    model_config = ConfigDict(populate_by_name=True)

    accuracy: Optional[float] = None
    precision: Optional[float] = None
    recall: Optional[float] = None
    f1: Optional[float] = None
    roc_auc: Optional[float] = Field(default=None, alias="rocAuc")
    pr_auc: Optional[float] = Field(default=None, alias="prAuc")
    # 混淆矩阵 [[TN, FP], [FN, TP]]
    confusion_matrix: Optional[List[List[int]]] = Field(default=None, alias="confusionMatrix")


class ModelExportItem(BaseModel):
    """单个导出模型（XGBoost-Code / History / Fusion 各一条）。"""

    model_config = ConfigDict(populate_by_name=True)

    model_code: str = Field(..., alias="modelCode")
    feature_group: str = Field(..., alias="featureGroup")
    model_version: str = Field(..., alias="modelVersion")
    split_method: str = Field(default="TIME_BASED", alias="splitMethod")
    train_samples: int = Field(default=0, alias="trainSamples")
    test_samples: int = Field(default=0, alias="testSamples")
    positive: int = 0
    negative: int = 0
    metrics: ExportMetrics = Field(default_factory=ExportMetrics)
    model_file_path: Optional[str] = Field(default=None, alias="modelFilePath")
    train_time_ms: int = Field(default=0, alias="trainTimeMs")


class ResultsExportRequest(BaseModel):
    """POST /api/engine/results/export 请求体。"""

    model_config = ConfigDict(populate_by_name=True)

    label_statistics: LabelStatistics = Field(
        default_factory=LabelStatistics, alias="labelStatistics")
    dataset_statistics: DatasetStatistics = Field(
        default_factory=DatasetStatistics, alias="datasetStatistics")
    split_strategy: SplitStrategy = Field(
        default_factory=SplitStrategy, alias="splitStrategy")
    feature_version: str = Field(default="v1", alias="featureVersion")
    random_state: int = Field(default=42, alias="randomState")
    test_size: float = Field(default=0.2, alias="testSize")
    # 本次实验运行时间（Server 生成，格式 yyyy-MM-dd HH:mm:ss）
    run_time: str = Field(default="", alias="runTime")
    models: List[ModelExportItem] = Field(default_factory=list)


class ResultsExportResult(BaseModel):
    """导出结果：两个文件的绝对路径与导出模型数。"""

    model_config = ConfigDict(populate_by_name=True)

    json_path: str = Field(default="", alias="jsonPath")
    csv_path: str = Field(default="", alias="csvPath")
    models_exported: int = Field(default=0, alias="modelsExported")
