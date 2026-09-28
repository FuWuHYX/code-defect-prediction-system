"""缺陷预测相关 Schema。"""

from typing import Optional

from pydantic import BaseModel, Field


class PredictionRequest(BaseModel):
    """缺陷预测请求（当前阶段不执行真实模型推理）。"""

    commit_hash: str = Field(..., min_length=1, description="Commit Hash")
    # 模型标识：xgboost_jit / codebert_classifier / fusion_model
    model_code: str = Field(default="fusion_model", description="预测模型标识")
    # 可携带已提取的特征（真实阶段由特征模块或后端提供）
    features: Optional[dict[str, float]] = Field(default=None, description="代码特征（可选）")
    # 分类阈值
    threshold: float = Field(default=0.5, ge=0.0, le=1.0, description="缺陷判定阈值")


class PredictionResponse(BaseModel):
    """缺陷预测响应（模拟数据）。"""

    commit_hash: str = Field(..., description="Commit Hash")
    model_code: str = Field(..., description="实际使用的模型标识")
    # 预测标签：1 缺陷 / 0 正常
    prediction_label: int = Field(..., description="预测标签：1缺陷 0正常")
    defect_probability: float = Field(..., ge=0.0, le=1.0, description="缺陷概率")
    normal_probability: float = Field(..., ge=0.0, le=1.0, description="正常概率")
    # 风险等级：LOW / MEDIUM / HIGH
    risk_level: str = Field(..., description="风险等级：LOW/MEDIUM/HIGH")
    threshold_value: float = Field(..., description="判定阈值")
    inference_time_ms: int = Field(..., description="推理耗时（毫秒，模拟）")
    note: str = Field(default="当前为模拟预测结果，未加载真实 XGBoost/CodeBERT/融合模型")
