import { fileURLToPath, URL } from "node:url";
import { readFileSync } from "node:fs";
import path from "node:path";

import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// 项目根目录（vite.config.js 位于 code-defect-web/ 下）
const PROJECT_ROOT = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "..");
const MANAGER_RUNTIME_FILE = path.join(PROJECT_ROOT, ".manager-runtime.json");

/**
 * 仅开发期生效：把 Manager 运行时发现文件（含 8123 被占用后自动顺延的实际端口）
 * 以同源接口暴露给浏览器：GET /manager-runtime -> {host,port,pid,startedAt}。
 * 浏览器无法读取本地文件，故由 Vite 开发服务器代读；不引入任何依赖。
 */
function managerRuntimePlugin() {
  return {
    name: "manager-runtime-discovery",
    configureServer(server) {
      server.middlewares.use("/manager-runtime", (req, res) => {
        try {
          const body = readFileSync(MANAGER_RUNTIME_FILE, "utf-8");
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.statusCode = 200;
          res.end(body);
        } catch {
          res.statusCode = 404;
          res.end(JSON.stringify({ code: 404, message: "manager runtime file not found" }));
        }
      });
    },
  };
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue(), managerRuntimePlugin()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  // echarts 体量大且仅 Dashboard 页使用，显式纳入预构建（单入口 'echarts'），
  // 避免首次打开首页时按需预构建造成的等待与 reload 抖动。
  optimizeDeps: {
    include: ["echarts"],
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
  build: {
    // element-plus 为全量注册（main.js），打成独立 chunk 后未 gzip 约 1.1MB
    //（gzip 约 352KB，可长期缓存）；echarts 全量引入并独立分包（约 1MB，
    // 仅 Dashboard 页懒加载，不进首屏）。
    // 业务主包在分包后仅约 10KB，故将体积告警阈值上调到 1200KB，
    // 仅用于容纳这两个已知的第三方 vendor chunk，不掩盖业务代码膨胀。
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      output: {
        // 第三方重依赖独立分包（rolldown 下 manualChunks 仅支持函数形式）：
        // - echarts 仅 DashboardView 使用，随该页面 chunk 按需加载，不进首屏
        // - element-plus（全量注册）与图标独立分包
        // - vue 全家桶 + axios 作为基础 vendor
        manualChunks(id) {
          if (!id.includes("node_modules")) return;
          if (id.includes("echarts")) return "echarts";
          if (id.includes("element-plus") || id.includes("@element-plus")) {
            return "element-plus";
          }
          if (
            /[\\/]node_modules[\\/](vue|@vue|vue-router|pinia|axios)[\\/]/.test(
              id,
            )
          ) {
            return "vendor";
          }
        },
      },
    },
  },
});
