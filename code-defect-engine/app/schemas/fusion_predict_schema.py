"""在线 Final Fusion 预测 + SHAP 解释接口 Schema（对外 camelCase）。"""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.fusion.fusion_config import (
    DEFECT_DECISION_THRESHOLD,
    EMBEDDING_DIM,
    FUSION_DIM,
    JIT_DIM,
)


class FeatureContributionSchema(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    feature_name: str = Field(serialization_alias="featureName")
    feature_display_name: str = Field(serialization_alias="featureDisplayName")
    feature_value: Optional[float] = Field(
        default=None, serialization_alias="featureValue"
    )
    shap_value: float = Field(serialization_alias="shapValue")
    abs_shap_value: float = Field(serialization_alias="absShapValue")
    rank: Optional[int] = Field(default=None, serialization_alias="rank")
    contribution: str = Field(
        description="RISK=推向缺陷，SAFE=推向正常，NEUTRAL=中性（|shap|<=1e-8）",
    )


class ShapBlockSchema(BaseModel):
    """SHAP 解释块；解释失败时 status=FAILED 且带错误信息，但不影响预测结果。"""

    model_config = ConfigDict(populate_by_name=True)

    status: str = Field(description="SUCCESS / FAILED")
    explainer_type: Optional[str] = Field(
        default=None, serialization_alias="explainerType"
    )
    value_unit: Optional[str] = Field(default=None, serialization_alias="valueUnit")
    base_value: Optional[float] = Field(default=None, serialization_alias="baseValue")
    prediction_value: Optional[float] = Field(
        default=None, serialization_alias="predictionValue"
    )
    defect_probability: Optional[float] = Field(
        default=None, serialization_alias="defectProbability"
    )
    top_n: int = Field(serialization_alias="topN")
    jit_contributions: List[FeatureContributionSchema] = Field(
        default_factory=list, serialization_alias="jitContributions"
    )
    semantic_total_contribution: Optional[float] = Field(
        default=None, serialization_alias="semanticTotalContribution"
    )
    semantic_abs_contribution: Optional[float] = Field(
        default=None, serialization_alias="semanticAbsContribution"
    )
    semantic_feature: Optional[FeatureContributionSchema] = Field(
        default=None, serialization_alias="semanticFeature"
    )
    error_code: Optional[str] = Field(
        default=None, serialization_alias="errorCode"
    )
    error_message: Optional[str] = Field(
        default=None, serialization_alias="errorMessage"
    )


class FusionOnlinePredictResponse(BaseModel):
    """POST /api/engine/predict/{commitId} 成功响应 data 节点。"""

    model_config = ConfigDict(populate_by_name=True)

    commit_id: int = Field(serialization_alias="commitId")
    model_id: int = Field(serialization_alias="modelId")
    model_code: str = Field(serialization_alias="modelCode")
    model_version: str = Field(serialization_alias="modelVersion")
    model_name: str = Field(serialization_alias="modelName")
    prediction_label: int = Field(serialization_alias="predictionLabel")
    defect_probability: float = Field(serialization_alias="defectProbability")
    normal_probability: float = Field(serialization_alias="normalProbability")
    risk_level: str = Field(serialization_alias="riskLevel")
    threshold_value: float = Field(
        default=DEFECT_DECISION_THRESHOLD, serialization_alias="thresholdValue"
    )
    inference_time_ms: int = Field(serialization_alias="inferenceTimeMs")
    jit_dim: int = Field(default=JIT_DIM, serialization_alias="jitDim")
    embedding_dim: int = Field(
        default=EMBEDDING_DIM, serialization_alias="embeddingDim"
    )
    fusion_dim: int = Field(default=FUSION_DIM, serialization_alias="fusionDim")
    diff_source: Optional[str] = Field(
        default=None, serialization_alias="diffSource"
    )
    embedding_cache_hit: bool = Field(serialization_alias="embeddingCacheHit")
    sanitized_jit_cells: int = Field(
        default=0, serialization_alias="sanitizedJitCells"
    )
    shap: Optional[ShapBlockSchema] = None
