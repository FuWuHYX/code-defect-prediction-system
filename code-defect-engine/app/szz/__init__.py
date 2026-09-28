"""SZZ（Sliwerski-Zimmermann-Zeller）缺陷诱导提交候选识别。

本包只产出“候选标签”与人工复核材料，默认绝不修改正式 defect_label：
    bug-fixing commit（Message 规则识别，无 LLM）
        -> 解析 Fix Diff 中的【旧代码删除行】（不用新增行）
        -> git blame 父版本旧路径（批量、缓存）
        -> 追溯 Bug-inducing commit 候选
        -> 聚合 / 置信度 / 导出 evidence 与 review 文件

标签保护由 review_import 强制：仅 review_result=ACCEPT 且
defect_label IS NULL 的行可在显式 --apply 后写入 label_source=SZZ。
"""
