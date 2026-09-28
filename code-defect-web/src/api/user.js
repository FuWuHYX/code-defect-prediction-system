import request from '@/utils/request'

/**
 * 用户管理接口模块（仅 ADMIN，后端 /api/users/** 有角色校验）
 */

/**
 * 分页查询用户
 * GET /api/users
 * @param {{page?:number, size?:number, username?:string, role?:string, status?:number}} params
 */
export function getUserPage(params) {
  return request.get('/users', { params })
}

/**
 * 用户详情
 * GET /api/users/{id}
 * @param {number} id
 */
export function getUserDetail(id) {
  return request.get(`/users/${id}`)
}

/**
 * 新增用户
 * POST /api/users
 * @param {{username:string, password:string, nickname?:string, email?:string, role?:string, status?:number}} data
 */
export function createUser(data) {
  return request.post('/users', data)
}

/**
 * 编辑用户（username 不可修改，password 缺省不更新）
 * PUT /api/users/{id}
 */
export function updateUser(id, data) {
  return request.put(`/users/${id}`, data)
}

/**
 * 删除用户（后端逻辑删除）
 * DELETE /api/users/{id}
 */
export function deleteUser(id) {
  return request.delete(`/users/${id}`)
}

/**
 * 启用 / 禁用用户
 * PUT /api/users/{id}/status?status=0|1
 */
export function setUserStatus(id, status) {
  return request.put(`/users/${id}/status`, null, { params: { status } })
}
