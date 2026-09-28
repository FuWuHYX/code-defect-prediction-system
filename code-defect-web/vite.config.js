import { fileURLToPath, URL } from "node:url";

import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      // 前端请求 /api/** 将被代理到后端 http://localhost:8080/api/**
      "/api": {
        target: "http://localhost:8080",
        changeOrigin: true,
      },
      // 头像等上传文件：/uploads/** 直接代理到后端静态资源
      "/uploads": {
        target: "http://localhost:8080",
        changeOrigin: true,
      },
    },
  },
});
