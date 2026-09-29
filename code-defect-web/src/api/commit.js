import request from '@/utils/request'

/**
 * Commit 模块接口
 * 统一走 /api/projects/{projectId}/commits（开发环境由 Vite 代理到 http://localhost:8080）
 */

/**
 * 解析项目仓库 Commit 历史并入库（幂等，重复 Commit 自动跳过）
 * 读取本地仓库可能耗时，放宽超时到 5 分钟
 * @param {number|string} projectId 项目ID
 * @param {object} [data] 预留参数（如 limit）
 */
export function parseProjectCommits(projectId, data = {}) {
  return request.post(`/projects/${projectId}/commits/parse`, data, {
    timeout: 5 * 60 * 1000
  })
}

/**
 * 分页查询项目 Commit 列表
 * @param {number|string} projectId 项目ID
 * @param {{ page?: number, size?: number, keyword?: string, author?: string, riskLevel?: string }} params
 * @param {object} [config] Axios 配置（如 { silent: true } 由页面自行处理 403/404）
 */
export function getProjectCommits(projectId, params, config = {}) {
  return request.get(`/projects/${projectId}/commits`, { params, ...config })
}

/**
 * 解析单个 Commit 的修改文件与 Git Diff，写入 commit_file 并回填统计（幂等）
 * Git 差异解析可能耗时，放宽超时到 5 分钟
 * @param {number|string} commitId commit_info 主键 ID
 */
export function parseCommitDiff(commitId) {
  return request.post(`/commits/${commitId}/diff/parse`, {}, {
    timeout: 5 * 60 * 1000
  })
}

/**
 * 查询 Commit 详情：基本信息 + addedLines/deletedLines/changedFiles + 修改文件列表（不含 diffText）
 * @param {number|string} commitId commit_info 主键 ID
 * @param {object} [config] Axios 配置（如 { silent: true } 由页面自行处理 403/404）
 */
export function getCommitDetail(commitId, config = {}) {
  return request.get(`/commits/${commitId}`, config)
}

/**
 * 查询单个修改文件详情（含真实 Git Diff 文本）
 * @param {number|string} fileId commit_file 主键 ID
 */
export function getCommitFileDetail(fileId) {
  return request.get(`/commit-files/${fileId}`)
}

/**
 * 提取 Commit 代码特征 + 变更行为特征并写入 feature_data（幂等，重复提取更新同版本）
 * 需扫描 Git 历史，放宽超时到 5 分钟
 * @param {number|string} commitId commit_info 主键 ID
 * @param {string} [featureVersion] 特征版本，默认 v1
 */
export function extractCommitFeatures(commitId, featureVersion = 'v1') {
  return request.post(`/commits/${commitId}/features/extract`, {}, {
    params: { featureVersion },
    timeout: 5 * 60 * 1000
  })
}

/**
 * 查询 Commit 已生成的特征（静默：未提取时后端返回 404，由调用方自行处理，不弹全局错误）
 * @param {number|string} commitId commit_info 主键 ID
 * @param {{ featureVersion?: string }} [params]
 */
export function getCommitFeatures(commitId, params = {}) {
  return request.get(`/commits/${commitId}/features`, { params, silent: true })
}
