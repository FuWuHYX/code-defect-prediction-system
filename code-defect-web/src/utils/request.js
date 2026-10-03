import axios from 'axios'
import { ElMessage } from 'element-plus'

/**
 * 全局唯一 Axios 实例
 * - baseURL: /api，开发环境由 Vite 代理转发到 http://localhost:8080
 * - 页面/接口模块统一 import request from '@/utils/request'，不要重复创建实例
 */
const request = axios.create({
  baseURL: '/api',
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json;charset=UTF-8'
  }
})

const TOKEN_KEY = 'code_defect_token'
// 与 stores/user.js 中的 USER_KEY 保持一致；401 时需同步清除，避免残留管理员身份
const USER_KEY = 'code_defect_user'

/* ---------------- 请求拦截器：预留 Token 处理 ---------------- */
request.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem(TOKEN_KEY)
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (error) => Promise.reject(error)
)

/* ---------------- 响应拦截器：统一错误处理 ---------------- */
// 401 去重守卫：首页并行请求同时 401 时，只弹一次提示、跳转一次
let redirecting = false
function redirectToLogin(showMessage = true) {
  if (redirecting) return
  redirecting = true
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
  if (showMessage) ElMessage.error('登录状态已失效，请重新登录')
  const redirect = encodeURIComponent(
    window.location.pathname + window.location.search
  )
  // 整页跳转后 JS 环境销毁，redirecting 无需复位
  window.location.href = `/login?redirect=${redirect}`
}

/**
 * 将「HTTP 200 + body.code 非 200」的业务失败归一化为类 HTTP 错误，
 * 使调用方可以统一通过 error.response.status 区分 403/404/503 等场景
 */
function toBizError(res, config) {
  const bizError = new Error(res.message || 'Business Error')
  bizError.response = { status: res.code, data: res, config }
  return bizError
}

/**
 * 登录接口自身返回 401 表示「凭证被拒」（用户名/密码错误），
 * 不是「会话过期」：不能清态跳转，否则登录页会整页刷新、吞掉错误提示。
 */
function isAuthLoginAttempt(config) {
  return Boolean(config?.url && config.url.includes('/auth/login'))
}

request.interceptors.response.use(
  (response) => {
    const res = response.data

    // 后端统一返回结构 { code, message, data }：code 为 0 或 200 视为业务成功
    const isBizFailure =
      res && typeof res === 'object' && 'code' in res && res.code !== 0 && res.code !== 200
    if (!isBizFailure) {
      return res
    }

    // 401 必须清态回登录页，避免身份残留；但登录接口的 401 是凭证错误，仅提示
    if (res.code === 401) {
      if (isAuthLoginAttempt(response.config)) {
        ElMessage.error(res.message || '用户名或密码错误')
      } else {
        redirectToLogin()
      }
      return Promise.reject(toBizError(res, response.config))
    }

    // silent 请求：不弹全局错误提示，但错误照常抛出，
    // 由页面自行处理（如 403/404 结果页、健康检查 DOWN、轮询重试）
    if (response.config?.silent) {
      return Promise.reject(toBizError(res, response.config))
    }

    ElMessage.error(res.message || '请求失败')
    return Promise.reject(toBizError(res, response.config))
  },
  (error) => {
    const status = error.response?.status

    // HTTP 401：会话失效需清理登录态并回登录页；
    // 但登录接口自身的 401 是凭证被拒，保留表单状态，仅提示后端错误信息
    if (status === 401) {
      if (isAuthLoginAttempt(error.config)) {
        if (!error.config?.silent) {
          ElMessage.error(error.response?.data?.message || '用户名或密码错误')
        }
        return Promise.reject(error)
      }
      // 避免 silent 轮询/健康检查在会话失效后把用户留在死会话页面（silent 仅免提示）
      redirectToLogin(!error.config?.silent)
      return Promise.reject(error)
    }

    // 静默请求：网络异常 / HTTP 错误状态直接拒绝，不弹全局提示
    if (error.config?.silent) {
      return Promise.reject(error)
    }

    ElMessage.error(
      error.response?.data?.message || error.message || '网络异常，请稍后重试'
    )
    return Promise.reject(error)
  }
)

export default request
