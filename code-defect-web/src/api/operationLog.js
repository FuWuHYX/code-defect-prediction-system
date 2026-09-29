import request from '@/utils/request'

/**
 * 操作审计日志接口模块（仅 ADMIN，后端 /api/operation-logs/** 有角色校验）
 */

/**
 * 分页查询操作日志
 * GET /api/operation-logs
 * @param {{
 *   page?:number, size?:number, username?:string, operation?:string,
 *   module?:string, resultStatus?:string, projectId?:number,
 *   startTime?:string, endTime?:string
 * }} params 时间格式 yyyy-MM-dd HH:mm:ss
 */
export function getOperationLogPage(params) {
  return request.get('/operation-logs', { params })
}

/**
 * 按当前筛选条件导出 CSV（UTF-8 BOM，Excel 直开）
 * GET /api/operation-logs/export
 * @returns {Promise<Blob>} CSV 文件二进制
 */
export function exportOperationLogs(params) {
  return request.get('/operation-logs/export', {
    params,
    responseType: 'blob'
  })
}
