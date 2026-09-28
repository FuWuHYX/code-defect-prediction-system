import request from '@/utils/request'

/**
 * 查询模型列表（按创建时间倒序）
 */
export function getModels() {
  return request.get('/models')
}

/**
 * 训练 XGBoost Baseline 模型（需扫描样本并调用 Python 引擎，放宽超时到 5 分钟）
 * @param {{ featureVersion?: string, testSize?: number, randomState?: number, featureGroup?: string, splitMethod?: string }} [data]
 */
export function trainModel(data = {}) {
  return request.post('/models/train', data, {
    timeout: 5 * 60 * 1000
  })
}

/**
 * 三组特征对比实验：CODE / HISTORY / FUSION 同数据同划分各训练一个模型
 * @param {{ featureVersion?: string, testSize?: number, randomState?: number, splitMethod?: string }} [data]
 */
export function trainComparison(data = {}) {
  return request.post('/models/compare', data, {
    timeout: 5 * 60 * 1000
  })
}

/**
 * 训练 CodeBERT Semantic Baseline（CodeBERT CLS 768 维语义向量 + LogisticRegression）
 * 首次运行需下载/加载 CodeBERT 且在 CPU 上批量编码，超时放宽到 20 分钟
 * @param {{ testSize?: number, randomState?: number, splitMethod?: string }} [data]
 */
export function trainSemanticModel(data = {}) {
  return request.post('/models/semantic/train', data, {
    timeout: 20 * 60 * 1000
  })
}
