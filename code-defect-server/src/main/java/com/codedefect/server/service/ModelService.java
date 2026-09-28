package com.codedefect.server.service;

import java.util.List;

import com.codedefect.server.dto.ModelTrainRequestDTO;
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
     * 查询全部模型（按创建时间倒序）。
     */
    List<ModelVO> list();
}
