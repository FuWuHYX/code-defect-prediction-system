"""统一重训练阶段的集中配置：全部为新文件名，绝不覆盖旧实验产物。

旧产物（只读引用，用于新旧客观对比）：
    results/baseline_experiment.json            XGBoost v3（TIME_BASED 80/20）
    results/codebert_semantic_experiment.json   Semantic LR v1
    outputs/codebert_test_metrics.json          CodeBERT Fine-tuning（旧 best ckpt）

新产物（本阶段生成）：
    results/final_label_audit.{json,csv}                重新审计的标签实况
    results/final_experiment_split.json                 统一固化 split（唯一事实源）
    data/finetune/commit_dataset_final.json             统一 CodeBERT 文本数据集
    results/retrained_xgboost_experiment.json           XGB×3 重训明细
    results/retrained_codebert_semantic.{json,csv}      Semantic LR 重训实验
    results/retrained_codebert_comparison.json          Semantic LR vs Fine-tuning
    outputs/codebert_final_test_metrics.json            新 Fine-tuning test 指标
    outputs/codebert_final_predictions.csv              新 Fine-tuning test 预测
    checkpoints/codebert_defect_final_{best,last}       新微调 checkpoint
    results/retrained_model_comparison.{json,csv}       五模型统一对比
    data/fusion/fusion_dataset.npz                      783 维融合特征数据
    results/fusion_dataset_report.json                  fusion 数据质检报告
"""

import os
from pathlib import Path

from app.core.config import BASE_DIR
from app.finetune.finetune_config import (
    CHECKPOINT_DIR,
    FINETUNE_DATA_DIR,
    OUTPUT_DIR,
    RESULTS_DIR,
)

# ---------------------------------------------------------------
# 统一 split / 数据 / 审计
# ---------------------------------------------------------------
FINAL_SPLIT_JSON: Path = RESULTS_DIR / "final_experiment_split.json"
FINAL_DATASET_JSON: Path = FINETUNE_DATA_DIR / "commit_dataset_final.json"
FINAL_LABEL_AUDIT_JSON: Path = RESULTS_DIR / "final_label_audit.json"
FINAL_LABEL_AUDIT_CSV: Path = RESULTS_DIR / "final_label_audit.csv"

# ---------------------------------------------------------------
# 统一重训练产物
# ---------------------------------------------------------------
MODELS_DIR: Path = BASE_DIR / "models"

RETRAINED_XGB_JSON: Path = RESULTS_DIR / "retrained_xgboost_experiment.json"

RETRAINED_SEMANTIC_JSON: Path = RESULTS_DIR / "retrained_codebert_semantic.json"
RETRAINED_SEMANTIC_CSV: Path = RESULTS_DIR / "retrained_codebert_semantic.csv"
RETRAINED_CODEBERT_COMPARISON_JSON: Path = (
    RESULTS_DIR / "retrained_codebert_comparison.json"
)

FINAL_FT_BEST_DIR: Path = CHECKPOINT_DIR / "codebert_defect_final_best"
FINAL_FT_LAST_DIR: Path = CHECKPOINT_DIR / "codebert_defect_final_last"
FINAL_FT_TEST_METRICS_JSON: Path = OUTPUT_DIR / "codebert_final_test_metrics.json"
FINAL_FT_PREDICTIONS_CSV: Path = OUTPUT_DIR / "codebert_final_predictions.csv"

FINETUNE_MODEL_CODE = "CODEBERT_FINETUNE"
FINETUNE_MODEL_NAME = "CodeBERT Fine-tuning"

# ---------------------------------------------------------------
# 五模型统一对比
# ---------------------------------------------------------------
RETRAINED_COMPARISON_JSON: Path = RESULTS_DIR / "retrained_model_comparison.json"
RETRAINED_COMPARISON_CSV: Path = RESULTS_DIR / "retrained_model_comparison.csv"

# ---------------------------------------------------------------
# Final Fusion 前置数据（本阶段只准备，不训练）
# ---------------------------------------------------------------
FUSION_DIR: Path = BASE_DIR / "data" / "fusion"
FUSION_NPZ: Path = FUSION_DIR / "fusion_dataset.npz"
FUSION_REPORT_JSON: Path = RESULTS_DIR / "fusion_dataset_report.json"

# ---------------------------------------------------------------
# 固化实验参数
# ---------------------------------------------------------------
RANDOM_SEED: int = int(os.getenv("FINAL_RANDOM_SEED", "42"))
VAL_RATIO: float = float(os.getenv("FINAL_VAL_RATIO", "0.15"))
TEST_RATIO: float = float(os.getenv("FINAL_TEST_RATIO", "0.15"))
SPLIT_STRATEGY = "STRATIFIED_70_15_15"

JIT_DIM: int = 15
EMBEDDING_DIM: int = 768
FUSION_DIM: int = JIT_DIM + EMBEDDING_DIM  # 783，硬约束

# XGBoost 三组：(对比文件中的展示名, model_code, 特征组)
XGB_GROUP_SPECS = (
    ("XGBoost-Code", "xgboost-code", "CODE"),
    ("XGBoost-History", "xgboost-history", "HISTORY"),
    ("XGBoost-Fusion", "xgboost-fusion", "FUSION"),
)
