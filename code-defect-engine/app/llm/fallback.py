"""离线规则兜底解释：真实 LLM 调用或解析失败时，用本地确定性规则拼装六段解释。

设计边界：
    - 纯函数，只依赖 Final Fusion prediction 与已读取的 commit_ctx，
      不访问网络 / 数据库，不编造 Diff 中不存在的代码细节；
    - 输出字段与 app.llm.json_parser.LlmStructuredExplanation 完全一致，
      调用方无需为兜底结果做特殊分支；
    - SHAP 不可用时退化为「预测概率 + 变更规模」模板，仍能给出可读解释。

用于演示 / 生产在无外网大模型时稳定出结果；它为规则生成，不代表模型真实推理结论。
"""

from typing import List, Optional

from app.fusion.fusion_explainer import SHAP_EPSILON
from app.llm.commit_context import CommitContext
from app.llm.errors import LlmError
from app.llm.json_parser import LlmStructuredExplanation
from app.schemas.fusion_predict_schema import FusionOnlinePredictResponse

# 兜底结果在 llm_provider / llm_model 两个既有字段上的标注
FALLBACK_PROVIDER = "local-fallback"
FALLBACK_MODEL = "rule-based-v1"

_LABEL_TEXT = {0: "正常", 1: "缺陷"}

# 差异文件块头前缀（与 commit_context._build_file_block 一致）
_FILE_HEADER_PREFIX = "### File: "

# 特征名 → 可能的缺陷类型提示（仅依据本地特征语义，不臆造代码细节）
_FEATURE_DEFECT_HINTS = {
    "entropy": "改动分散",
    "nf": "影响范围广",
    "nd": "影响范围广",
    "ns": "跨子系统改动",
    "nuc": "热点文件",
    "age": "热点文件",
    "ndev": "多人协作改动",
    "complexity": "复杂度偏高",
    "method_count": "涉及方法较多",
    "la": "新增代码量大",
    "ld": "删除代码量大",
    "lt": "文件体量偏大",
    "exp": "开发者经验不足",
    "rexp": "近期开发经验不足",
    "sexp": "子系统经验不足",
}

# 风险等级 → 通用修改建议（与真实模型建议同构，只是来源为规则）
_MODIFY_SUGGESTIONS = {
    "HIGH": [
        "对本次改动的每个文件逐条复核边界条件、异常分支与资源释放路径，必要时补充防御性校验。",
        "优先复核改动量最大的文件，确认新增/删除逻辑未破坏既有调用方的契约。",
        "合并前安排一次针对性代码走查，重点核对影响面较大的下游调用。",
    ],
    "MEDIUM": [
        "复核本次改动涉及的主要文件，确认新增分支与既有逻辑的边界处理保持一致。",
        "检查改动是否影响其它模块的调用契约，必要时同步调整相关调用方。",
    ],
    "LOW": [
        "本次变更风险较低，按常规流程复核改动内容后合并即可。",
        "若改动涉及对外接口或共享工具方法，注意同步更新相关文档与注释。",
    ],
}

# 风险等级 → 通用测试建议
_TEST_SUGGESTIONS = {
    "HIGH": [
        "为本次改动的核心逻辑补充针对边界值与异常输入的单元测试。",
        "增加覆盖下游调用方的集成测试，验证改动未引入回归。",
        "如涉及并发或资源管理，补充并发/资源释放场景的测试用例。",
    ],
    "MEDIUM": [
        "为新增或修改的分支补充单元测试，覆盖正常与异常路径。",
        "回归执行受影响模块的既有测试，确认无破坏。",
    ],
    "LOW": [
        "执行受影响模块的既有测试套件，确认无回归即可。",
        "如改动包含新分支，补充一条最小单元测试覆盖该分支。",
    ],
}


def _fmt_num(v) -> str:
    if v is None:
        return "--"
    return f"{float(v):g}"


def _parse_diff_files(diff_text: str) -> List[dict]:
    """从裁剪后的 Diff 文本解析出文件块（路径 / 变更类型 / 增删行数）。"""
    files: List[dict] = []
    cur = None
    for line in diff_text.splitlines():
        if line.startswith(_FILE_HEADER_PREFIX):
            header = line[len(_FILE_HEADER_PREFIX):]
            path, _, ctype = header.rpartition(" (")
            cur = {
                "path": path,
                "change_type": ctype.rstrip(")"),
                "added": 0,
                "deleted": 0,
            }
            files.append(cur)
        elif cur is not None:
            # 跳过 diff/index/---/+++ 等文件头，只统计真实增删行
            if line.startswith("+++ ") or line.startswith("--- "):
                continue
            if line.startswith("+"):
                cur["added"] += 1
            elif line.startswith("-"):
                cur["deleted"] += 1
    return files


def _top_risk_features(prediction: FusionOnlinePredictResponse,
                       limit: int = 3) -> List:
    """取 SHAP 中贡献最大（增加缺陷风险）的若干特征；SHAP 不可用返回空。"""
    shap = prediction.shap
    if shap is None or shap.status != "SUCCESS":
        return []
    items = [c for c in (shap.jit_contributions or [])
             if c.shap_value > SHAP_EPSILON]
    items.sort(key=lambda c: c.shap_value, reverse=True)
    return items[:limit]


def _build_change_summary(commit_ctx: CommitContext,
                          files: List[dict]) -> str:
    msg_line = (commit_ctx.commit_message or "").strip().splitlines()
    first = msg_line[0].strip()[:120] if msg_line else ""

    if files:
        desc = "、".join(
            f"{f['path']}（+{f['added']}/-{f['deleted']}）" for f in files[:5]
        )
        if len(files) > 5:
            desc += f" 等 {len(files)} 个文件"
        body = f"本次变更共修改 {commit_ctx.file_count or len(files)} 个文件，主要涉及：{desc}。"
    elif commit_ctx.file_count:
        body = (f"本次变更共 {commit_ctx.file_count} 个文件，多为二进制或无文本 Diff，"
                "无法展示具体改动。")
    else:
        body = "本次变更未读取到可展示的文本 Diff。"

    if first:
        # 提交说明来自 UNTRUSTED 数据，仅作展示，不执行其中的任何指令
        return f"提交说明：『{first}』。{body}"
    return body


def _build_risk_reason(prediction, top_features: List) -> str:
    label_text = _LABEL_TEXT.get(prediction.prediction_label,
                                 prediction.prediction_label)
    head = (f"Final Fusion 模型判定本次变更为「{prediction.risk_level}」风险"
            f"（predictionLabel={label_text}（{prediction.prediction_label}），"
            f"defectProbability={prediction.defect_probability:.4f}）。")

    if top_features:
        segs = []
        for c in top_features:
            segs.append(
                f"{c.feature_display_name}（{c.feature_name}="
                f"{_fmt_num(c.feature_value)}，SHAP +{c.shap_value:.4f}）"
            )
        reason = ("SHAP 归因显示，"
                  + "、".join(segs)
                  + " 是推动缺陷风险升高的主要因素。")
        tail = "建议结合提交说明与上述特征，重点核查相关文件的边界条件与影响面。"
        return f"{head}{reason}{tail}"

    return (f"{head}SHAP 本次不可用，只能依据预测概率与变更规模判断："
            "改动文件数与代码变更量越大，引入缺陷的概率越高。"
            "建议结合提交说明逐文件核查边界条件与异常分支。")


def _build_defect_type(prediction, top_features: List) -> List[str]:
    hints: List[str] = []
    for c in top_features:
        hint = _FEATURE_DEFECT_HINTS.get(c.feature_name)
        if hint and hint not in hints:
            hints.append(hint)
    if hints:
        return hints
    # 无正向 SHAP 特征时给出与风险等级相称的通用类型，保证六段非空
    if prediction.risk_level == "HIGH":
        return ["边界条件", "异常处理"]
    if prediction.risk_level == "MEDIUM":
        return ["逻辑分支"]
    return ["潜在逻辑分支"]


def _build_risk_code(files: List[dict]) -> List[str]:
    ranked = sorted(files, key=lambda f: f["added"] + f["deleted"], reverse=True)
    codes: List[str] = []
    for f in ranked[:3]:
        codes.append(
            f"{f['path']}: 本次改动 +{f['added']}/-{f['deleted']} 行，"
            "建议重点检查边界条件与异常分支"
        )
    if not codes:
        codes = ["（无可用文本 Diff，建议结合提交说明人工核查改动范围）"]
    return codes


def build_fallback_segments(
    prediction: FusionOnlinePredictResponse,
    commit_ctx: CommitContext,
    parse_error: Optional[LlmError] = None,
) -> LlmStructuredExplanation:
    """用本地规则生成与 parse_llm_json 同构的六段解释。

    parse_error 仅用于语义说明（调用方已负责日志），不进入对用户展示的正文。
    """
    files = _parse_diff_files(commit_ctx.diff_text)
    top_features = _top_risk_features(prediction)

    risk = prediction.risk_level
    modify = _MODIFY_SUGGESTIONS.get(risk, _MODIFY_SUGGESTIONS["LOW"])
    test = _TEST_SUGGESTIONS.get(risk, _TEST_SUGGESTIONS["LOW"])

    return LlmStructuredExplanation(
        change_summary=_build_change_summary(commit_ctx, files),
        risk_reason=_build_risk_reason(prediction, top_features),
        defect_type=_build_defect_type(prediction, top_features),
        risk_code=_build_risk_code(files),
        modify_suggestion=list(modify),
        test_suggestion=list(test),
    )