"""把在线预测响应中的可解释信息格式化为 LLM 可读文本。

只发送可解释内容：Top N 个 15 维 JIT 结构化特征 + 768 维语义聚合值；
绝不发送 embedding_1 ~ embedding_768。
"""

from typing import List

from app.fusion.fusion_explainer import SHAP_EPSILON
from app.schemas.fusion_predict_schema import FusionOnlinePredictResponse

_LABEL_TEXT = {0: "正常（0）", 1: "缺陷（1）"}


def _fmt(v) -> str:
    if v is None:
        return "--"
    return f"{float(v):.4f}"


def _direction_text(shap_value) -> str:
    """三态方向描述，与 fusion_explainer.SHAP_EPSILON 口径一致。"""
    v = shap_value or 0.0
    if v > SHAP_EPSILON:
        return "增加缺陷风险"
    if v < -SHAP_EPSILON:
        return "降低缺陷风险"
    return "中性"


def format_shap_context(prediction: FusionOnlinePredictResponse, top_n: int) -> str:
    """渲染 SHAP 上下文段落；SHAP 不可用时明确标注，禁止模型臆造贡献。"""
    lines: List[str] = [
        "【Final Fusion 模型预测结果（最终结论以该模型为准，禁止重新判定）】",
        f"- predictionLabel = {_LABEL_TEXT.get(prediction.prediction_label, prediction.prediction_label)}",
        f"- defectProbability = {prediction.defect_probability:.4f}",
        f"- normalProbability = {prediction.normal_probability:.4f}",
        f"- riskLevel = {prediction.risk_level}",
        f"- model = {prediction.model_code} {prediction.model_version}",
        "",
        "【SHAP 特征贡献（单位 log-odds；正值=增加缺陷风险，负值=降低缺陷风险）】",
    ]

    shap = prediction.shap
    if shap is not None and shap.status == "SUCCESS":
        lines.append(f"解释器：{shap.explainer_type}；baseValue={_fmt(shap.base_value)}；"
                     f"predictionValue={_fmt(shap.prediction_value)}")
        items = (shap.jit_contributions or [])[:max(1, top_n)]
        for c in items:
            value = "--" if c.feature_value is None else f"{float(c.feature_value):g}"
            direction = _direction_text(c.shap_value)
            lines.append(
                f"- {c.feature_display_name}（{c.feature_name}）= {value}，"
                f"SHAP = {_fmt(c.shap_value)}（{direction}）"
            )
        lines.append(
            f"- CodeBERT 语义总贡献 semanticTotalContribution = "
            f"{_fmt(shap.semantic_total_contribution)}（768 维已聚合，不逐维展开）"
        )
    else:
        reason = ""
        if shap is not None:
            reason = f"（{shap.error_code or ''}: {shap.error_message or ''}）"
        lines.append(
            f"SHAP 本次不可用{reason}。只能依据 Commit Diff 进行风险分析，"
            "不得编造任何 SHAP 数值或特征贡献。"
        )
    return "\n".join(lines)
