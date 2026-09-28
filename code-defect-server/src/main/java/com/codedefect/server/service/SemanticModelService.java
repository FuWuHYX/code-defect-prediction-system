package com.codedefect.server.service;

import com.codedefect.server.dto.ModelTrainRequestDTO;
import com.codedefect.server.vo.ModelVO;

/**
 * CodeBERT 语义模型 Service：
 * 基于与 XGBoost 实验完全相同的已标注 Commit / 标签 / 划分，
 * 调用 Engine 提取 CodeBERT 语义向量并训练独立的语义 Baseline。
 */
public interface SemanticModelService {

    /**
     * 训练 CodeBERT Semantic Baseline 并写入 model_info（model_type=SEMANTIC）。
     */
    ModelVO train(ModelTrainRequestDTO request);
}
