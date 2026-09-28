"""Final Fusion 阶段集中配置（路径 / 模型标识 / 固定超参 / 风险阈值）。

风险阈值沿用 finetune_config 的单一配置源（RISK_LOW_THRESHOLD /
RISK_HIGH_THRESHOLD，环境变量可调），不重复定义第二份；
split / 数据 / 维度常量沿用 app.retrain.retrain_config 的唯一定义，
保证与 fusion_dataset.npz 构建时口径完全一致。
"""

from app.finetune.finetune_config import (
    RISK_HIGH_THRESHOLD,
    RISK_LOW_THRESHOLD,
)
from app.retrain.retrain_config import (
    EMBEDDING_DIM,
    FINAL_SPLIT_JSON,
    FUSION_DIM,
    FUSION_NPZ,
    JIT_DIM,
    MODELS_DIR,
    RANDOM_SEED,
    RESULTS_DIR,
    SPLIT_STRATEGY,
)

# ---------------------------------------------------------------
# 两个 Final Fusion 模型标识（写入 model_info）
# ---------------------------------------------------------------
FUSION_MODEL_TYPE = "FUSION"

FINAL_FUSION_LR_NAME = "Final Fusion-LR"
FINAL_FUSION_LR_CODE = "FINAL_FUSION_LR"
FINAL_FUSION_LR_STEM = "final-fusion-lr"
FINAL_FUSION_LR_FRAMEWORK = "scikit-learn"

FINAL_FUSION_XGB_NAME = "Final Fusion-XGBoost"
FINAL_FUSION_XGB_CODE = "FINAL_FUSION_XGBOOST"
FINAL_FUSION_XGB_STEM = "final-fusion-xgboost"
FINAL_FUSION_XGB_FRAMEWORK = "XGBoost"

# ---------------------------------------------------------------
# 固定超参（不做自动调参）
# ---------------------------------------------------------------
# LR：按用户建议固定；StandardScaler 在 Pipeline 内且只会在 train 上 fit
LR_MAX_ITER = 3000
LR_CLASS_WEIGHT = "balanced"
LR_SOLVER = "lbfgs"  # sklearn 默认
LR_PENALTY = "l2"    # sklearn 默认

# 决策阈值（label = 1 当且仅当 p_defect >= 0.5），与风险等级阈值区分
DEFECT_DECISION_THRESHOLD = 0.5

# ---------------------------------------------------------------
# 本阶段产物（全部为新文件，不覆盖任何旧产物）
# ---------------------------------------------------------------
FINAL_FUSION_EXPERIMENT_JSON = RESULTS_DIR / "final_fusion_experiment.json"
FINAL_FUSION_COMPARISON_JSON = RESULTS_DIR / "final_fusion_comparison.json"
FINAL_FUSION_COMPARISON_CSV = RESULTS_DIR / "final_fusion_comparison.csv"

# 五模型对比文件（只读输入，追加两个 Fusion 模型）
RETRAINED_COMPARISON_JSON = RESULTS_DIR / "retrained_model_comparison.json"

# 特征布局（训练 / 推理必须严格一致的单一顺序源）
FEATURE_LAYOUT = "JIT(15) + CodeBERT_CLS(768)"

__all__ = [
    "RISK_LOW_THRESHOLD",
    "RISK_HIGH_THRESHOLD",
    "DEFECT_DECISION_THRESHOLD",
    "EMBEDDING_DIM",
    "FINAL_SPLIT_JSON",
    "FUSION_DIM",
    "FUSION_NPZ",
    "JIT_DIM",
    "MODELS_DIR",
    "RANDOM_SEED",
    "RESULTS_DIR",
    "SPLIT_STRATEGY",
    "FUSION_MODEL_TYPE",
    "FINAL_FUSION_LR_NAME",
    "FINAL_FUSION_LR_CODE",
    "FINAL_FUSION_LR_STEM",
    "FINAL_FUSION_LR_FRAMEWORK",
    "FINAL_FUSION_XGB_NAME",
    "FINAL_FUSION_XGB_CODE",
    "FINAL_FUSION_XGB_STEM",
    "FINAL_FUSION_XGB_FRAMEWORK",
    "LR_MAX_ITER",
    "LR_CLASS_WEIGHT",
    "LR_SOLVER",
    "LR_PENALTY",
    "FINAL_FUSION_EXPERIMENT_JSON",
    "FINAL_FUSION_COMPARISON_JSON",
    "FINAL_FUSION_COMPARISON_CSV",
    "RETRAINED_COMPARISON_JSON",
    "FEATURE_LAYOUT",
]
