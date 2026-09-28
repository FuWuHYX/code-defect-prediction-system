"""数据集版本管理：去重指纹、split 升级、版本化构建。

子模块：
    dedup     sample fingerprint（SHA256(normalized_commit_message+normalized_diff)）
              与 duplicate_group 标记
    splits    STRATIFIED_RANDOM / TIME_BASED / PROJECT_HOLDOUT（防泄漏校验）
    builder   data/datasets/dataset_vXXX 构建与 manifest（禁覆盖旧数据集）

设计约束：
    - 旧 64 条固定实验（STRATIFIED_70_15_15 seed=42）完全不受影响；
    - 重复样本标记后不进入 split，避免 train/test 泄漏；
    - 任何已有 dataset_vXXX 目录都绝不覆盖。
"""
