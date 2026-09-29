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

/**
 * 设为线上激活模型（仅 FINAL_FUSION_LR / FINAL_FUSION_XGBOOST，ADMIN）
 * @param {number|string} id 模型ID
 * @param {object} [options]
 * @param {boolean} [options.force=false] 指标异常 / 样本过少时二次确认强制激活
 * @param {boolean} [options.silent=false] 静默业务错误（由调用方自行处理 412 门禁）
 */
export function activateModel(id, { force = false, silent = false } = {}) {
  return request.post(`/models/${id}/activate`, null, {
    params: { force },
    silent
  })
}

/**
 * 启用模型（ADMIN）
 * @param {number|string} id 模型ID
 */
export function enableModel(id) {
  return request.post(`/models/${id}/enable`)
}

/**
 * 停用模型（ADMIN；当前激活模型后端会拒绝）
 * @param {number|string} id 模型ID
 */
export function disableModel(id) {
  return request.post(`/models/${id}/disable`)
}

/**
 * 物理删除模型（ADMIN；被预测记录引用的模型后端会拒绝）
 * @param {number|string} id 模型ID
 */
export function deleteModel(id) {
  return request.delete(`/models/${id}`)
}

/**
 * 查询 commit 标签治理统计（正/负/未标注等，任何登录用户可调用）。
 * Final Fusion 训练弹窗用于训练前样本确认。
 * @param {object} [config] Axios 配置（Dashboard 静默加载可传 { silent: true }）
 */
export function getLabelStats(config = {}) {
  return request.get('/labels/stats', config)
}

/**
 * 发起 Final Fusion 线上模型后台训练（仅 ADMIN）：
 * 引擎同步预检后立即返回任务 id，前端轮询 getFusionTrainTask。
 * @returns {Promise<{taskId: string}>}
 */
export function trainFinalFusion() {
  return request.post('/models/fusion/train', {}, {
    timeout: 30 * 1000
  })
}

/**
 * 查询 Final Fusion 训练任务进度
 * @param {string} taskId 引擎任务 id
 */
export function getFusionTrainTask(taskId) {
  return request.get(`/models/fusion/tasks/${taskId}`)
}
