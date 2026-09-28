"""Final Fusion Classifier 阶段包。

输入固定为 data/fusion/fusion_dataset.npz（15 维 JIT + 768 维 CodeBERT
CLS embedding = 783 维）与 results/final_experiment_split.json 固化
split，本阶段：

1. 训练 Final Fusion-LR（StandardScaler 只 fit train + LogisticRegression）；
2. 训练 Final Fusion-XGBoost（复用既有 XGBoost 训练风格，类别不平衡加权）；
3. 七模型统一客观对比；
4. 提供离线单 commit 推理服务（不写 prediction_result / 不写任何业务表）。

本阶段不做 SHAP / LLM / Dashboard / 自动调参 / 重做 SZZ / 重做 CodeBERT。
"""
