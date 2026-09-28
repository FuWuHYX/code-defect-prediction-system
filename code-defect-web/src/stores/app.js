import { defineStore } from 'pinia'

/**
 * 应用全局状态（侧边栏折叠等基础 UI 状态）
 */
export const useAppStore = defineStore('app', {
  state: () => ({
    sidebarCollapsed: false
  }),
  actions: {
    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed
    },
    setSidebar(collapsed) {
      this.sidebarCollapsed = collapsed
    }
  }
})
