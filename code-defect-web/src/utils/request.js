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
request.interceptors.response.use(
  (response) => {
    const res = response.data

    // 静默请求（如健康检查）：业务 code 非 200 属于预期结果，
    // 不弹错误提示，原样返回由调用方自行判断 code/data
    if (response.config?.silent) {
      return res
    }

    // 预留：后端统一返回结构 { code, message, data }
    // code 为 0 或 200 视为业务成功，其余弹出错误提示
    if (res && typeof res === 'object' && 'code' in res) {
      if (res.code !== 0 && res.code !== 200) {
        ElMessage.error(res.message || '请求失败')
        return Promise.reject(new Error(res.message || 'Business Error'))
      }
    }
    return res
  },
  (error) => {
    // 静默请求：网络异常 / HTTP 错误状态直接拒绝，不弹全局提示、不跳登录
    if (error.config?.silent) {
      return Promise.reject(error)
    }

    const status = error.response?.status
    const message = error.response?.data?.message

    if (status === 401) {
      // 登录态失效：清理 Token 与用户信息并携带当前路由跳转登录页，登录成功后回跳原页面
      localStorage.removeItem(TOKEN_KEY)
      localStorage.removeItem(USER_KEY)
      ElMessage.error('登录状态已失效，请重新登录')
      const redirect = encodeURIComponent(
        window.location.pathname + window.location.search
      )
      window.location.href = `/login?redirect=${redirect}`
      return Promise.reject(error)
    }

    ElMessage.error(message || error.message || '网络异常，请稍后重试')
    return Promise.reject(error)
  }
)

export default request
