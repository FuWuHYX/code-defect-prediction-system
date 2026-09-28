"""扩充标签后的统一重训练阶段（Final Fusion 前置准备）。

本包职责：
    1. 重新审计数据库标签（defect_label 0/1/NULL × MANUAL/DATASET/SZZ）；
    2. 生成统一实验样本清单（defect_label IS NOT NULL 的同一批样本，
       所有模型禁止各自重新筛样本）；
    3. 固化 70/15/15 stratified split（random_seed=42），
       落盘 results/final_experiment_split.json，五模型统一消费；
    4. 在同一 split 上重训 XGBoost-Code/History/Fusion、
       CodeBERT Semantic LR、CodeBERT Fine-tuning（新版本号，不覆盖旧产物）；
    5. 汇总 results/retrained_model_comparison.{json,csv}；
    6. 准备 783 维（15 JIT + 768 CodeBERT embedding）fusion dataset：
       data/fusion/fusion_dataset.npz + results/fusion_dataset_report.json。

本阶段不训练 Final Fusion Classifier，不做 SHAP / LLM / prediction_result /
Dashboard / 在线预测接口 / 自动调参，不写任何 defect_label。
"""
