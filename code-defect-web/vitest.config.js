import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

// Vitest 独立配置（不影响 vite build / dev 的 manualChunks 等产物配置），
// 仅复刻解析别名与 Vue SFC 支持。
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  test: {
    environment: 'jsdom',
    include: ['src/tests/**/*.spec.js'],
    globals: false
  }
})
