"""Final Fusion 模型的 SHAP 可解释分析（783 维，双层展示）。

解释器选择：
    - Final Fusion-XGBoost：shap.TreeExplainer（树模型专用，毫秒级）；
    - Final Fusion-LR（StandardScaler + LogisticRegression Pipeline）：
      shap.LinearExplainer。Scaler 是对角线性变换，先将系数换算回原始
      特征尺度（coef/scale_、截距平移），再对原始 783 维背景样本解释，
      得到的逐特征 log-odds 贡献与"先标准化再解释"数值完全一致。

输出单位：base_value / shap_value / prediction_value 均为 log-odds（边际），
满足 base_value + Σ shap = logit(p_defect)。

双层聚合（768 个 embedding 维度不直接暴露）：
    1. 前 15 维 JIT 结构化特征逐条给出 feature_value / shap_value / rank；
    2. 后 768 维 CodeBERT 语义贡献求和为 semantic_total_contribution。

背景样本：fusion_dataset.npz 的统一 train split（只读，禁止重划分），
SHAP 只在请求时懒加载，避免导入即占内存。
"""

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

from app.core.logger import get_logger
from app.fusion.fusion_config import FUSION_DIM, FUSION_NPZ, FINAL_SPLIT_JSON, JIT_DIM
from app.fusion.fusion_data import load_fusion_arrays
from app.schemas.model_schema import FEATURE_NAMES

logger = get_logger(__name__)

TREE_EXPLAINER = "TreeExplainer"
LINEAR_EXPLAINER = "LinearExplainer"

# JIT 特征中文展示名（落 shap_result.feature_display_name / 前端展示）
JIT_DISPLAY_NAMES = {
    "la": "新增代码行数",
    "ld": "删除代码行数",
    "lt": "文件变更前总行数",
    "complexity": "圈复杂度",
    "method_count": "方法数量",
    "nf": "修改文件数",
    "nd": "修改目录数",
    "ns": "修改子系统数",
    "entropy": "修改熵",
    "nuc": "近期修改文件数",
    "age": "平均距上次修改时间",
    "ndev": "参与开发者数",
    "exp": "开发者经验",
    "rexp": "近期开发经验",
    "sexp": "子系统经验",
}

SEMANTIC_FEATURE_NAME = "CODEBERT_SEMANTIC_TOTAL"
SEMANTIC_DISPLAY_NAME = "CodeBERT 语义贡献（768维聚合）"

# SHAP 三态判定阈值：|贡献| <= 该值视为中性（NEUTRAL），
# 避免把 0（或浮点噪声级）贡献误标为 SAFE“降风险”。
SHAP_EPSILON = 1e-8

# 贡献方向标签
CONTRIBUTION_RISK = "RISK"        # 推向缺陷（增风险）
CONTRIBUTION_SAFE = "SAFE"        # 推向正常（降风险）
CONTRIBUTION_NEUTRAL = "NEUTRAL"  # 中性（无实质贡献）


class FusionShapError(RuntimeError):
    """SHAP 解释失败（解释器初始化 / 维度异常 / 结果非法等）。"""


@dataclass
class FeatureContribution:
    feature_name: str
    feature_display_name: str
    feature_value: Optional[float]
    shap_value: float
    abs_shap_value: float
    rank: Optional[int]
    contribution: str            # RISK（推向缺陷）/ SAFE（推向正常）/ NEUTRAL（中性）

    def to_dict(self) -> dict:
        return {
            "feature_name": self.feature_name,
            "feature_display_name": self.feature_display_name,
            "feature_value": self.feature_value,
            "shap_value": self.shap_value,
            "abs_shap_value": self.abs_shap_value,
            "rank": self.rank,
            "contribution": self.contribution,
        }


@dataclass
class FusionExplanation:
    explainer_type: str
    value_unit: str                      # LOG_ODDS
    base_value: float
    prediction_value: float              # base + 全部 783 维贡献之和
    defect_probability: float
    jit_contributions: List[FeatureContribution] = field(default_factory=list)
    semantic_total_contribution: float = 0.0
    semantic_abs_contribution: float = 0.0
    semantic_feature: Optional[FeatureContribution] = None
    jit_dim: int = JIT_DIM
    embedding_dim: int = FUSION_DIM - JIT_DIM


def _contribution_label(v: float) -> str:
    """SHAP 贡献三态判定（log-odds 单位）。

    shap > +eps  → RISK（推向缺陷 / 增风险）
    shap < -eps  → SAFE（推向正常 / 降风险）
    |shap| <= eps → NEUTRAL（中性，不参与风险方向描述）
    """
    if v > SHAP_EPSILON:
        return CONTRIBUTION_RISK
    if v < -SHAP_EPSILON:
        return CONTRIBUTION_SAFE
    return CONTRIBUTION_NEUTRAL


class FusionExplainer:
    """对已加载的 FusionPredictor 做单样本 SHAP 解释。"""

    def __init__(self, predictor, *, npz_path=FUSION_NPZ, split_json=FINAL_SPLIT_JSON):
        self.predictor = predictor
        self._npz_path = npz_path
        self._split_json = split_json
        self._background: Optional[np.ndarray] = None
        self._explainer = None

    # -- 懒加载 --------------------------------------------------------

    def _load_background(self) -> np.ndarray:
        if self._background is None:
            arrays = load_fusion_arrays(
                npz_path=self._npz_path, split_json=self._split_json, validate=True
            )
            X_train, _ = arrays.xy("train")
            if X_train.ndim != 2 or X_train.shape[1] != FUSION_DIM:
                raise FusionShapError(
                    f"SHAP 背景训练集维度异常：{X_train.shape}，expect (n,{FUSION_DIM})"
                )
            self._background = np.asarray(X_train, dtype=np.float32)
            logger.info(
                "shap background loaded: %s train samples x %s",
                self._background.shape[0], FUSION_DIM,
            )
        return self._background

    def _ensure_explainer(self):
        if self._explainer is not None:
            return
        self.predictor._ensure_model()
        model = self.predictor._model
        background = self._load_background()
        kind = self.predictor.kind
        try:
            import shap

            if kind == "xgboost":
                # 二分类 XGBClassifier：shap 0.52 返回 (n,783) log-odds；
                # 防御性地兼容老版本 (n,783,2)。
                self._explainer = shap.TreeExplainer(model)
                self.explainer_type = TREE_EXPLAINER
            elif kind == "lr":
                scaler = model.named_steps["scaler"]
                logreg = model.named_steps["logreg"]
                # 换算到原始特征尺度的等效线性模型
                scale = np.asarray(scaler.scale_, dtype=np.float64)
                if np.any(scale == 0):
                    raise FusionShapError("StandardScaler 出现 scale_=0，无法解释")
                coef_raw = np.asarray(logreg.coef_[0], dtype=np.float64) / scale
                intercept_eff = float(
                    np.asarray(logreg.intercept_)[0]
                    - np.sum(
                        np.asarray(logreg.coef_[0], dtype=np.float64)
                        * np.asarray(scaler.mean_, dtype=np.float64)
                        / scale
                    )
                )
                from sklearn.linear_model import LogisticRegression

                shell = LogisticRegression()
                shell.coef_ = coef_raw.reshape(1, -1)
                shell.intercept_ = np.array([intercept_eff], dtype=np.float64)
                shell.classes_ = np.array([0, 1])
                # link="logit"：输出 log-odds 贡献，与 TreeExplainer 同口径
                self._explainer = shap.LinearExplainer(shell, background)
                self.explainer_type = LINEAR_EXPLAINER
            else:
                raise FusionShapError(f"不支持 SHAP 的模型类型：{kind}")
        except FusionShapError:
            raise
        except Exception as e:
            raise FusionShapError(f"SHAP 解释器初始化失败：{e}") from e
        logger.info("shap explainer ready: %s (%s)", self.explainer_type, kind)

    # -- 解释 ----------------------------------------------------------

    def explain(self, X: np.ndarray, defect_probability: float) -> FusionExplanation:
        X = np.asarray(X, dtype=np.float32)
        if X.shape != (1, FUSION_DIM):
            raise FusionShapError(
                f"SHAP 输入维度异常：{X.shape}，expect (1,{FUSION_DIM})"
            )
        if not np.isfinite(X).all():
            raise FusionShapError("SHAP 输入存在 NaN/Inf，拒绝解释")
        self._ensure_explainer()

        try:
            values = self._explainer.shap_values(X)
        except Exception as e:
            raise FusionShapError(f"SHAP 值计算失败：{e}") from e

        values = np.asarray(values, dtype=np.float64)
        # 兼容 (1,783) / (1,783,2) / list 两类别
        if values.ndim == 3:
            values = values[0, :, 1]
        elif values.ndim == 2:
            values = values[0]
        else:
            raise FusionShapError(f"SHAP 输出维度非法：{values.shape}")
        if values.shape != (FUSION_DIM,):
            raise FusionShapError(
                f"SHAP 特征维度异常：{values.shape}，expect ({FUSION_DIM},)"
            )
        if not np.isfinite(values).all():
            raise FusionShapError("SHAP 输出存在 NaN/Inf，拒绝返回")

        base_value = self._base_value_for_positive_class()
        prediction_value = float(base_value + values.sum())
        if not np.isfinite(base_value) or not np.isfinite(prediction_value):
            raise FusionShapError("SHAP base/prediction 非有限值")

        x_row = X[0]
        jit_items = []
        for i, name in enumerate(FEATURE_NAMES):
            v = float(values[i])
            jit_items.append(FeatureContribution(
                feature_name=name,
                feature_display_name=JIT_DISPLAY_NAMES.get(name, name),
                feature_value=round(float(x_row[i]), 6),
                shap_value=round(v, 6),
                abs_shap_value=round(abs(v), 6),
                rank=None,
                contribution=_contribution_label(v),
            ))
        # 仅在 15 个 JIT 特征内部按 |贡献| 排序
        jit_items.sort(key=lambda c: c.abs_shap_value, reverse=True)
        for rank, item in enumerate(jit_items, start=1):
            item.rank = rank

        semantic_values = values[JIT_DIM:]
        semantic_total = float(semantic_values.sum())
        semantic_feature = FeatureContribution(
            feature_name=SEMANTIC_FEATURE_NAME,
            feature_display_name=SEMANTIC_DISPLAY_NAME,
            feature_value=None,
            shap_value=round(semantic_total, 6),
            abs_shap_value=round(abs(semantic_total), 6),
            rank=None,
            contribution=_contribution_label(semantic_total),
        )

        return FusionExplanation(
            explainer_type=self.explainer_type,
            value_unit="LOG_ODDS",
            base_value=round(float(base_value), 6),
            prediction_value=round(prediction_value, 6),
            defect_probability=round(float(defect_probability), 6),
            jit_contributions=jit_items,
            semantic_total_contribution=round(semantic_total, 6),
            semantic_abs_contribution=round(abs(semantic_total), 6),
            semantic_feature=semantic_feature,
        )

    def _base_value_for_positive_class(self) -> float:
        """取正类（defect）基准值；兼容标量 / ndarray / list。"""
        ev = getattr(self._explainer, "expected_value", None)
        ev = np.asarray(ev, dtype=np.float64)
        if ev.ndim == 0:
            return float(ev)
        # 两类别 [normal, defect] → 取 defect
        return float(ev[-1])
