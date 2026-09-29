import request from "@/utils/request";

/**
 * 认证与个人中心接口模块
 */

/**
 * 登录（账号支持用户名 / 手机号 / 邮箱，后端自动识别）
 * POST /api/auth/login
 * @param {{account:string, password:string}} data
 * @returns {Promise<{code:number, data:{token:string,userId:number,username:string,nickname:string,role:string}}>}
 */
export function login(data) {
  return request.post("/auth/login", data);
}

/**
 * 注册（成功即登录，返回结构与 login 一致）
 * POST /api/auth/register
 * @param {{username:string, account:string, password:string}} data
 *   username 5 位以上纯字母；account 为邮箱或 11 位手机号
 */
export function register(data) {
  return request.post("/auth/register", data);
}

/**
 * 登出（JWT 无状态，服务端仅记录审计日志；前端随后清除本地登录态）
 * POST /api/auth/logout
 */
export function logout() {
  return request.post("/auth/logout");
}

/**
 * 用户名可用性实时检测（公开接口）
 * GET /api/auth/check-username?username=xxx
 * @returns {Promise<{code:number, data:{available:boolean}}>}
 */
export function checkUsernameAvailable(username) {
  return request.get("/auth/check-username", { params: { username } });
}

/**
 * 当前登录用户（需 Token）
 * GET /api/auth/me
 */
export function getCurrentUser() {
  return request.get("/auth/me");
}

/**
 * 个人中心：查询当前用户资料
 * GET /api/users/profile
 */
export function getProfile() {
  return request.get("/users/profile");
}

/**
 * 个人中心：修改昵称 / 邮箱 / 手机号
 * PUT /api/users/profile
 * @param {{nickname?:string, email?:string, phone?:string}} data
 */
export function updateProfile(data) {
  return request.put("/users/profile", data);
}

/**
 * 修改密码（成功后前端需清除 Token 重新登录）
 * PUT /api/users/password
 * @param {{oldPassword:string, newPassword:string}} data
 */
export function changePassword(data) {
  return request.put("/users/password", data);
}

/**
 * 自助注销账号（后端逻辑删除 is_deleted=1，主体取自 Token，无需传用户标识）
 * DELETE /api/users/profile
 */
export function deactivateAccount() {
  return request.delete("/users/profile");
}

/**
 * 上传头像（multipart/form-data，字段名 file）
 * POST /api/users/avatar → { code, data: { url: '/uploads/avatars/xxx.png' } }
 * @param {FormData} formData 含 file 字段
 */
export function uploadAvatar(formData) {
  // axios 实例默认 Content-Type 为 JSON，FormData 需显式覆盖为 multipart
  return request.post("/users/avatar", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
}
