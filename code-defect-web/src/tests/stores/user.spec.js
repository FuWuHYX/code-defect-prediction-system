import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useUserStore } from '@/stores/user'

// user store 以 localStorage 持久化 token / userInfo，jsdom 提供同源 localStorage
describe('useUserStore', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
  })

  it('无持久化数据时为未登录默认态', () => {
    const store = useUserStore()
    expect(store.token).toBe('')
    expect(store.isLoggedIn).toBe(false)
    expect(store.isAdmin).toBe(false)
    expect(store.displayName).toBe('未登录')
  })

  it('setToken 同步持久化到 localStorage', () => {
    const store = useUserStore()
    store.setToken('jwt-abc')
    expect(store.token).toBe('jwt-abc')
    expect(store.isLoggedIn).toBe(true)
    expect(localStorage.getItem('code_defect_token')).toBe('jwt-abc')
  })

  it('isAdmin 严格按 role === ADMIN 计算', () => {
    const store = useUserStore()
    store.setUserInfo({ username: 'testuser', role: 'USER' })
    expect(store.isAdmin).toBe(false)
    store.setUserInfo({ username: 'admin', role: 'ADMIN' })
    expect(store.isAdmin).toBe(true)
    store.setUserInfo({ username: 'x', role: '' })
    expect(store.isAdmin).toBe(false)
  })

  it('logout 清理内存态与持久化数据', () => {
    const store = useUserStore()
    store.setToken('jwt-abc')
    store.setUserInfo({ username: 'admin', role: 'ADMIN' })
    store.logout()
    expect(store.token).toBe('')
    expect(store.isLoggedIn).toBe(false)
    expect(store.isAdmin).toBe(false)
    expect(localStorage.getItem('code_defect_token')).toBeNull()
    expect(localStorage.getItem('code_defect_user')).toBeNull()
  })

  it('localStorage 已存在 token 时初始态即恢复登录', () => {
    localStorage.setItem('code_defect_token', 'jwt-persist')
    localStorage.setItem(
      'code_defect_user',
      JSON.stringify({ id: 2, username: 'testuser', nickname: '测试用户', role: 'USER' })
    )
    const store = useUserStore()
    expect(store.isLoggedIn).toBe(true)
    expect(store.userInfo.username).toBe('testuser')
    expect(store.isAdmin).toBe(false)
    expect(store.displayName).toBe('测试用户')
  })
})
