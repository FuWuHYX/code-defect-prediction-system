"""增量训练子包（本阶段新增，不影响既有全量训练链路）。

组成：
    delta.py       dataset_delta 计算 + 旧样本回放混合（REPLAY_RATIO 可配置）
    trainer.py     XGBoost xgb_model 增量 / SGDClassifier partial_fit 增量
                   + 类别防灾 + 版本管理（绝不覆盖旧模型）
    evaluation.py  增量评估四口径（old test / new val / new test / combined /
                   project holdout）+ v1_vs_v2 对比报告

硬约束：
    - 旧模型文件只读，新模型一律保存为新版本（v{N}_incremental）；
    - 增量数据单类别拒绝训练；极度失衡输出统计并警告；
    - 模型 metadata 记录 base_model / base_dataset / incremental_samples。
"""
