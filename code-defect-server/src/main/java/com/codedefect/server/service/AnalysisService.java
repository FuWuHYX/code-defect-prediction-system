package com.codedefect.server.service;

import java.util.Map;

/**
 * 模型分析服务：阈值-混淆矩阵模拟与全局 SHAP 汇总（只读，数据由 Engine 计算）。
 */
public interface AnalysisService {

    /** 指定阈值下的混淆指标 + 阈值曲线。 */
    Map<String, Object> confusion(Long projectId, Long modelId, Double threshold);

    /** 全局 SHAP 特征贡献汇总。 */
    Map<String, Object> globalShap(Long projectId, Long modelId, Integer topN,
                                   Boolean onlyLabeled);
}
