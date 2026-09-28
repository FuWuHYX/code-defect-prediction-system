"""可解释分析占位接口（SHAP + LLM）。

当前阶段返回模拟解释数据，不执行真实 SHAP 分析与 LLM 调用。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.schemas.common import ApiResponse
from app.schemas.explanation_schema import (
    ExplanationRequest,
    ExplanationResponse,
    ShapFeature,
)

router = APIRouter()
logger = get_logger(__name__)


def _mock_shap_features() -> list[ShapFeature]:
    """构造一组模拟 SHAP 特征贡献（按贡献度排序）。"""
    mock_rows = [
        ("la", 0.31, "RISK"),
        ("entropy", 0.22, "RISK"),
        ("nuc", 0.15, "RISK"),
        ("complexity", 0.09, "RISK"),
        ("exp", -0.07, "SAFE"),
        ("age", -0.04, "SAFE"),
    ]
    return [
        ShapFeature(feature_name=name, shap_value=value, contribution=direction, rank_no=index)
        for index, (name, value, direction) in enumerate(mock_rows, start=1)
    ]


@router.post("/explain", response_model=ApiResponse[ExplanationResponse], summary="可解释分析（模拟）")
def explain(request: ExplanationRequest) -> ApiResponse[ExplanationResponse]:
    """接收预测结果信息并返回模拟的 SHAP 贡献与 AI 解释。"""
    logger.info(
        "explanation requested: commit_hash=%s, model=%s",
        request.commit_hash,
        request.model_code,
    )

    response = ExplanationResponse(
        commit_hash=request.commit_hash,
        shap_features=_mock_shap_features(),
        risk_reason="（模拟）本次变更新增行数较多、修改分布熵偏高且相关文件历史修改频繁，"
        "存在较高的引入回归缺陷风险。",
        modify_suggestions=[
            "（模拟）将本次大改动拆分为多个小提交，降低单次变更复杂度。",
            "（模拟）对高频修改文件中的核心方法补充空值与边界条件处理。",
        ],
        test_suggestions=[
            "（模拟）针对受影响模块补充单元测试并提高分支覆盖率。",
            "（模拟）执行一次完整回归测试，重点关注变更文件的关联调用链。",
        ],
    )
    return ApiResponse(data=response)
