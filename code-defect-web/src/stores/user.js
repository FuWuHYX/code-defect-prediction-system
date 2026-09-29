import { defineStore } from 'pinia'
import { login as loginApi, getCurrentUser, logout as logoutApi } from '@/api/auth'

const TOKEN_KEY = 'code_defect_token'
const USER_KEY = 'code_defect_user'

function readStoredUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY)) || {}
  } catch (e) {
    return {}
  }
}

/**
 * 用户状态：token + 当前用户信息（localStorage 持久化，刷新后恢复）。
 * 登录成功保存 token 与用户；刷新页面调用 loadCurrentUser() 经 /auth/me 恢复校验。
 */
export const useUserStore = defineStore('user', {
  state: () => ({
    token: localStorage.getItem(TOKEN_KEY) || '',
    userInfo: {
      id: null,
      username: '',
      nickname: '',
      role: '',
      ...(localStorage.getItem(TOKEN_KEY) ? readStoredUser() : {})
    }
  }),
  getters: {
    isLoggedIn: (state) => Boolean(state.token),
    isAdmin: (state) => state.userInfo.role === 'ADMIN',
    displayName: (state) => state.userInfo.nickname || state.userInfo.username || '未登录'
  },
  actions: {
    setToken(token) {
      this.token = token
      localStorage.setItem(TOKEN_KEY, token)
    },
    setUserInfo(info) {
      this.userInfo = { ...this.userInfo, ...info }
      localStorage.setItem(USER_KEY, JSON.stringify(this.userInfo))
    },
    /** 登录：调后端接口，保存 token 与用户信息 */
    async login(form) {
      const res = await loginApi(form)
      if (res.code === 200 && res.data?.token) {
        this.setToken(res.data.token)
        this.setUserInfo({
          id: res.data.userId,
          username: res.data.username,
          nickname: res.data.nickname,
          role: res.data.role
        })
        // 拉取完整用户信息（含头像/性别），确保顶栏登录后立即显示头像
        await this.loadCurrentUser()
      }
      return res
    },
    /** 刷新页面恢复：有 token 时经 /auth/me 校验并刷新用户信息；失效则清理 */
    async loadCurrentUser() {
      if (!this.token) return null
      try {
        const res = await getCurrentUser()
        if (res.code === 200 && res.data) {
          this.setUserInfo({
            id: res.data.id,
            username: res.data.username,
            nickname: res.data.nickname,
            avatar: res.data.avatar || '',
            gender: res.data.gender ?? 0,
            role: res.data.role,
            phone: res.data.phone || ''
          })
          return res.data
        }
      } catch (e) {
        // 仅确认登录态失效（401/业务 401）才清除本地登录信息；
        // 网络抖动、超时、5xx 等临时错误保留登录态，避免误登出
        const status = e?.response?.status
        if (status === 401 || e?.code === 401) {
          this.logout()
        }
      }
      return null
    },
    /** 退出：清除 token、用户状态与持久化数据 */
    logout() {
      this.token = ''
      this.userInfo = { id: null, username: '', nickname: '', role: '' }
      localStorage.removeItem(TOKEN_KEY)
      localStorage.removeItem(USER_KEY)
    },
    /**
     * 主动退出：先通知服务端记录登出审计（失败不阻塞本地清理），再清除登录态。
     * 注意：401 被动失效时只应调用 logout()，避免循环请求。
     */
    async logoutRemote() {
      try {
        await logoutApi()
      } catch (e) {
        // 网络异常 / 接口失败不影响本地退出
      }
      this.logout()
    }
  }
})
