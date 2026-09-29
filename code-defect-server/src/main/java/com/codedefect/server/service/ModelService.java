package com.codedefect.server.service;

import java.util.List;

import com.codedefect.server.dto.ModelTrainRequestDTO;
import com.codedefect.server.vo.FusionTrainTaskVO;
import com.codedefect.server.vo.ModelVO;

/**
 * 模型管理 Service：XGBoost Baseline 训练 + 模型列表查询。
 */
public interface ModelService {

    /**
     * 训练 XGBoost Baseline 模型并写入 model_info。
     *
     * 流程：查询已治理标注 Commit → 关联 feature_data 组装样本
     * → 数据校验 → 调用 Engine → 保存 model_info。
     */
    ModelVO train(ModelTrainRequestDTO request);

    /**
     * 三组特征对比实验：CODE / HISTORY / FUSION 使用完全相同的样本、
     * 参数、划分方式与随机种子各训练一个模型，全部成功后一并写入 model_info。
     */
    List<ModelVO> compare(ModelTrainRequestDTO request);

    /**
     * 查询全部模型（按创建时间倒序），含激活状态 / 预测引用 / 文件存在性标记。
     */
    List<ModelVO> list();

    /**
     * 设为线上激活模型（仅 FINAL_FUSION_LR / FINAL_FUSION_XGBOOST）。
     * 事务内先清零同范围模型 is_default，再置目标为 1；
     * 停用中或模型文件缺失的模型拒绝激活。
     */
    ModelVO activate(Long id);

    /**
     * 设为线上激活模型（带上线门禁）。
     * 样本过少或关键指标异常时返回 412 要求二次确认；force=true 可强制激活。
     */
    ModelVO activate(Long id, boolean force);

    /**
     * 启用模型（status → 1）。
     */
    ModelVO enable(Long id);

    /**
     * 停用模型（status → 0）；当前线上激活模型拒绝停用。
     */
    ModelVO disable(Long id);

    /**
     * 物理删除模型；已被 prediction_result 引用或当前处于激活态的模型拒绝删除。
     */
    void delete(Long id);

    /**
     * 发起 Final Fusion 线上模型 Web 化训练（引擎后台线程执行）：
     * 引擎同步完成训练前校验（fusion_dataset.npz / 双类别 / MySQL 标签分布 /
     * 并发互斥）后立即返回任务 id；训练产出 LR / XGBOOST 两个候选并注册
     * model_info（is_default=0，训练≠上线，需另行 activate）。
     *
     * @return 引擎后台任务 id（fusion_train_ 开头）
     */
    String startFusionTrain();

    /**
     * 查询 Final Fusion 训练任务进度（PENDING/RUNNING/SUCCESS/FAILED）。
     */
    FusionTrainTaskVO getFusionTrainTask(String taskId);
}
