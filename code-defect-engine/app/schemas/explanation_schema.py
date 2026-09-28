"""可解释分析相关 Schema（SHAP + LLM）。"""

from typing import Optional

from pydantic import BaseModel, Field


class ShapFeature(BaseModel):
    """单个特征的 SHAP 贡献（模拟）。"""

    feature_name: str = Field(..., description="特征名称")
    shap_value: float = Field(..., description="SHAP 贡献值")
    # 影响方向：RISK 增风险 / SAFE 降风险 / NEUTRAL 中性
    contribution: str = Field(..., description="影响方向：RISK/SAFE/NEUTRAL")
    rank_no: int = Field(..., ge=1, description="贡献度排名")


class ExplanationRequest(BaseModel):
    """可解释分析请求（当前阶段不执行真实 SHAP/LLM）。"""

    commit_hash: str = Field(..., min_length=1, description="Commit Hash")
    # 关联后端 prediction_result 主键（可选）
    prediction_id: Optional[int] = Field(default=None, description="预测结果ID")
    model_code: str = Field(default="fusion_model", description="模型标识")


class ExplanationResponse(BaseModel):
    """可解释分析响应（模拟数据）。"""

    commit_hash: str = Field(..., description="Commit Hash")
    # SHAP 特征贡献列表
    shap_features: list[ShapFeature] = Field(default_factory=list, description="SHAP 特征贡献（模拟）")
    # LLM 风险原因分析
    risk_reason: str = Field(..., description="AI 风险原因分析（模拟）")
    # 修改建议
    modify_suggestions: list[str] = Field(default_factory=list, description="修改建议（模拟）")
    # 测试建议
    test_suggestions: list[str] = Field(default_factory=list, description="测试建议（模拟）")
    note: str = Field(default="当前为模拟解释数据，未执行真实 SHAP 分析与 LLM 调用")
