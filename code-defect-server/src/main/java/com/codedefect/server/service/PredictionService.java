package com.codedefect.server.service;

import com.codedefect.server.vo.PredictionShapVO;
import com.codedefect.server.vo.PredictionVO;

/**
 * 缺陷预测服务：Vue → Spring Boot → FastAPI Engine → Final Fusion 模型，
 * 预测结果与 SHAP 解释一律由本服务落库（prediction_result / shap_result）。
 */
public interface PredictionService {

    /**
     * 对指定 Commit 发起在线预测并 upsert prediction_result / shap_result。
     * 同一 commit + model 重复预测只更新，不新增重复记录。
     *
     * @param commitId Commit 主键
     * @param topN     SHAP 返回的 JIT 特征条数（1~15），null 取默认 10
     */
    PredictionVO predict(Long commitId, Integer topN);

    /**
     * 查询 Commit 最近一次预测结果（按更新时间倒序）。
     */
    PredictionVO getLatest(Long commitId);

    /**
     * 查询 Commit 最近一次预测的 SHAP 解释（Top N JIT 特征 + 语义聚合贡献）。
     */
    PredictionShapVO getShap(Long commitId, Integer topN);

    /**
     * 基于已有 Final Fusion 预测 + SHAP 调 Engine 生成 LLM 风险解释，
     * 并更新当前 prediction_result 行的 LLM 字段（不新增记录、不改预测字段）。
     * LLM 失败只更新 explanation_status=FAILED，不影响已有预测结果。
     *
     * @param commitId Commit 主键
     * @param topN     送入 LLM 的 SHAP JIT 条数（1~15），null 取默认 10
     * @param refresh  true 跳过引擎侧 LLM 解释缓存强制重新生成
     */
    PredictionVO generateExplanation(Long commitId, Integer topN, boolean refresh);
}
