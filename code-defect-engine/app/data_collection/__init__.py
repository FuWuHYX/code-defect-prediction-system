"""多项目数据采集与标签辅助（数据扩充阶段新增）。

子模块：
    config_loader       projects.yaml 解析与校验
    collector           多项目 clone/pull + Commit/Diff/特征采集（可断点续采）
    negative_candidates Safe Negative 候选规则（只出候选，不写标签）
    external_dataset    公开缺陷数据集导入接口（独立表，不碰 commit_info 标签）

本包所有数据库写入仅限：project（新建项目行）、commit_info / commit_file /
feature_data（采集写入）、external_dataset_sample（外部数据导入）。
defect_label 的写入仍只允许 app/szz/review_import.py 的人工审核流程。
"""
