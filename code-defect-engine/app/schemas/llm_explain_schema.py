"""LLM 风险解释接口 Schema（对外 camelCase）。

POST /api/engine/explain/{commitId} 成功响应 data 节点。
LLM 只解释不分类：预测标签/概率/风险等级随响应回传仅作上下文核对，
调用方必须以 prediction_result 中已落库的 Final Fusion 结果为准。
"""

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class LlmExplainResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    # -- Commit / Final Fusion 上下文（只读回传，不是 LLM 的决定） --
    commit_id: int = Field(serialization_alias="commitId")
    model_id: int = Field(serialization_alias="modelId")
    model_code: str = Field(serialization_alias="modelCode")
    model_version: str = Field(serialization_alias="modelVersion")
    model_name: str = Field(serialization_alias="modelName")
    prediction_label: int = Field(serialization_alias="predictionLabel")
    defect_probability: float = Field(serialization_alias="defectProbability")
    normal_probability: float = Field(serialization_alias="normalProbability")
    risk_level: str = Field(serialization_alias="riskLevel")

    # -- LLM 六段产物 --
    change_summary: str = Field(serialization_alias="changeSummary")
    risk_reason: str = Field(serialization_alias="riskReason")
    defect_type: List[str] = Field(
        default_factory=list, serialization_alias="defectType"
    )
    risk_code: List[str] = Field(
        default_factory=list, serialization_alias="riskCode"
    )
    modify_suggestion: List[str] = Field(
        default_factory=list, serialization_alias="modifySuggestion"
    )
    test_suggestion: List[str] = Field(
        default_factory=list, serialization_alias="testSuggestion"
    )

    # -- 调用元信息 --
    llm_provider: str = Field(serialization_alias="llmProvider")
    llm_model: str = Field(serialization_alias="llmModel")
    inference_time_ms: int = Field(serialization_alias="inferenceTimeMs")
    raw_response: str = Field(
        serialization_alias="rawResponse",
        description="模型原始文本（JSON 字符串），落 llm_raw_response",
    )

    # -- 输入裁剪 / 解释能力标记 --
    shap_available: bool = Field(serialization_alias="shapAvailable")
    diff_source: Optional[str] = Field(
        default=None, serialization_alias="diffSource"
    )
    diff_truncated: bool = Field(serialization_alias="diffTruncated")
    original_diff_chars: int = Field(serialization_alias="originalDiffChars")
    included_files: int = Field(serialization_alias="includedFiles")
    file_count: int = Field(serialization_alias="fileCount")
    top_n: int = Field(serialization_alias="topN")

    # -- 缓存标记（命中缓存时无真实 LLM 调用） --
    cached: bool = Field(default=False, serialization_alias="cached")
    cached_at: Optional[str] = Field(
        default=None, serialization_alias="cachedAt"
    )
