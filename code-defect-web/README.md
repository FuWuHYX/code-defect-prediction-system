# code-defect-web

《基于代码特征与大语言模型融合的代码变更缺陷预测及可解释分析系统》的**前端 SPA**：
项目仓库管理、Commit 级缺陷预测、SHAP 与大模型可解释分析、模型管理、
B-SZZ 缺陷标注审核、数据看板与系统管理。

- 开发端口：`5173`（Vite dev server，`/api`、`/uploads` 代理到后端 :8080）
- 生产形态：`vite build` 静态产物，由 Nginx 托管并反代 `/api`（见 `nginx.conf`）
- 访问入口：开发环境 <http://localhost:5173>；容器编排后 <http://localhost:8088>

## 技术栈

| 分类 | 选型 |
| --- | --- |
| 框架 | Vue 3.5（`<script setup>` 组合式 API） |
| 构建 | Vite 8（rolldown 内核）+ @vitejs/plugin-vue 6 |
| UI | Element Plus 2.14（全量注册）+ @element-plus/icons-vue |
| 图表 | ECharts 6（全量引入，独立分包、随看板页懒加载） |
| 状态 / 路由 | Pinia 4、Vue Router 4（history 模式，全页面懒加载） |
| HTTP | axios（单一实例 + 拦截器） |
| 代码编辑 | monaco-editor（Diff 查看） |
| 测试 | Vitest 4.1.11 + @vue/test-utils + jsdom（独立 `vitest.config.js`） |
| Node | 建议 Node 20 LTS |

> 安装依赖必须加 `--legacy-peer-deps`（本机 npm 的 peer 依赖解析问题，
> Docker 构建与 CI 中同样使用该参数）。Vitest 锁定 4.1.11（5.x 与当前 Node 环境不兼容）。

## 目录结构

```
code-defect-web/
├── package.json / package-lock.json
├── scripts/
│   └── start-manager.mjs   # npm run dev 前置：自举 Manager(:8123)，端口被占时顺延并写发现文件
├── vite.config.js          # 别名、:5173 代理、Manager 端口发现中间件、manualChunks 分包
├── vitest.config.js        # 独立测试配置（jsdom，匹配 src/tests/**/*.spec.js）
├── index.html
├── nginx.conf              # 生产 Nginx：SPA 回退 + /api 反代（含 SSE）
├── Dockerfile              # node:20-alpine 构建 → nginx:1.27-alpine 托管
└── src/
    ├── main.js             # 应用入口：Pinia / Router / ElementPlus / 图标全局注册
    ├── App.vue
    ├── api/                # 13 个业务接口模块（按后端域拆分，基于 utils/request）；
    │                       #   manager.js 调服务控制台，managerBase.js 负责 :8123 端口发现
    ├── layout/             # MainLayout / Sidebar / Header
    ├── views/              # 页面（auth/dashboard/project/commit/prediction/
    │                       #   explanation/model/user/system）
    ├── components/         # 通用组件：MetricCard、RiskTag、AccessResult、ServiceLauncherDialog
    ├── composables/        # useCountUp / useTypewriter / useLlmHealth
    ├── stores/             # Pinia：user（登录态/角色）、app（全局 UI 状态）
    ├── router/index.js     # 路由表 + 登录/角色守卫
    ├── utils/              # request(axios)、sse、dict、szz-decisions
    ├── assets/styles/      # 全局样式
    └── tests/              # Vitest：components / stores / unit
```

## 快速开始

```powershell
# 1. 安装依赖（首次，必须 legacy 模式）
npm install --legacy-peer-deps

# 2. 启动开发服务器
#    实际执行 `node scripts/start-manager.mjs && vite`：先自举 Manager(:8123) 再起 Vite。
#    8080/8000 无需提前手动启动——打开页面后用「服务启动」弹窗经 Manager 一键拉起即可。
npm run dev          # http://localhost:5173（Manager 控制台 http://localhost:8123）

# 3. 生产构建（需无 chunk 告警：第三方大依赖已做独立分包）
npm run build        # 产物在 dist/
npm run preview      # 本地预览构建产物

# 4. 单元测试（当前 3 个测试文件 / 16 个用例全部通过）
npm run test         # vitest run
npm run test:watch   # watch 模式
```

开发服务器代理规则（`vite.config.js`）：

- `/api/**` → `http://localhost:8080`（后端 REST）
- `/uploads/**` → `http://localhost:8080`（头像等静态资源）

前端本身无 `.env` 文件，所有请求都走相对路径 `/api`，由代理或生产 Nginx 转发。

## 服务自举与控制台（Manager :8123）

前端不直接 spawn 后端进程，而是通过独立的 **Manager 服务控制台**管理 Spring Boot(8080)
与 FastAPI(8000)，从而消除“业务服务全停时页面无法自举”的死锁：

- **自举**：`npm run dev` 前置脚本 `scripts/start-manager.mjs` 启动
  `code-defect-engine/manager/manager.py`；Manager 独立于两个业务服务常驻。
- **端口发现**：默认 :8123，被占用时 Manager 自动顺延并把实际端口写入项目根
  `.manager-runtime.json`；`api/managerBase.js` 与 Vite 开发中间件读取该文件发现端口，
  失败再回退 `FALLBACK_PORT=8123`。
- **交互**：`components/ServiceLauncherDialog.vue`（服务启动弹窗）调 `api/manager.js`
  发起启动/停止/重启，接口立即返回 `operationId`，前端轮询 `GET /operations/{id}`
  展示七态（STOPPED/STARTING/HEALTH_CHECKING/RUNNING/STOPPING/FAILED/UNKNOWN）与日志。
- 健康判定为真实 HTTP 200 + UP（Spring `/actuator/health`、FastAPI `/api/engine/health`），
  端口可连通不等于就绪。

## 页面与路由

| 路径 | 页面 | 访问 |
| --- | --- | --- |
| `/login` | 登录 | 公开 |
| `/dashboard` | 数据看板（风险分布、预测趋势、阈值模拟、全局 SHAP、标注漏斗、高风险列表） | 登录 |
| `/projects`、`/projects/create`、`/projects/:id/edit`、`/projects/:id` | 项目列表/新增/编辑/详情 | 登录（数据归属由后端收口） |
| `/projects/:projectId/commits`、`/commits`、`/commits/:id` | Commit 列表与详情（Diff、特征） | 登录 |
| `/prediction/:commitId?` | 缺陷预测（发起预测、风险等级、结果列表） | 登录 |
| `/explanation/:commitId?` | 可解释分析（SHAP 贡献 + LLM 自然语言解释） | 登录 |
| `/models` | 模型管理（JIT/语义/融合模型、激活启停、训练与对比入口） | 登录（写操作后端限 ADMIN） |
| `/users` | 用户管理 | 仅 ADMIN（路由 `meta.roles` 前端守卫 + 后端 403 双保险） |
| `/operation-logs` | 操作审计日志 | 登录（ADMIN 全部，USER 仅本人） |
| `/profile` | 个人中心（资料、密码、头像） | 登录 |

路由守卫（`router/index.js`）：未登录跳 `/login` 并带 `redirect` 回跳；
已登录访问登录页直入看板；刷新后按需拉取当前用户恢复角色；
`meta.roles` 不满足时提示并退回看板。

## 接口层约定（`src/utils/request.js`）

- 全局唯一 axios 实例，`baseURL: /api`，超时 15s；各页面只从 `@/api/*` 模块引方法，不重复建实例。
- Token 存 `localStorage`（键 `code_defect_token`），请求自动加 `Authorization: Bearer <token>`。
- 后端 `Result{code,message,data}`：拦截器对业务成功直接返回整个 body（调用方取 `.data`）；
  **HTTP 200 但 `body.code` 非 200/0 会被归一化成类 HTTP 错误**，
  调用方可在 `error.response.status` 读到 403/404/503 等业务码。
- 401（无论真实 HTTP 还是 body.code）一律清登录态并跳登录页。
- 请求配置传 `silent: true` 时不弹全局错误提示（健康探测、403/404 结果页、轮询场景使用）。
- SSE（训练/SZZ 进度）因 EventSource 不能自定义请求头，使用 `src/utils/sse.js`
  以 query 参数携带 token，对接后端 `/api/analysis-tasks/{id}/events`。

## 状态管理

- `stores/user.js`：当前用户信息、角色（`ADMIN`/`USER`）、登录态，持久化于
  `localStorage`（键 `code_defect_user`），401 时与 Token 同步清除。
- `stores/app.js`：全局 UI 状态（侧栏、服务健康卡片等）。
- 业务页面不直接写 localStorage，统一走 store / request 封装。

## 构建产物分包

`vite.config.js` 用 manualChunks 把第三方重依赖拆为独立 chunk：
`element-plus`（全量注册，未 gzip 约 1.1MB，长期缓存）、`echarts`（约 1MB，
仅看板页随路由 chunk 加载，不进首屏）、`vendor`（vue 全家桶 + axios）；
业务主包约 10KB。`chunkSizeWarningLimit` 设为 1200KB 仅容纳上述已知 vendor。

## 测试

Vitest 使用与构建隔离的 `vitest.config.js`（jsdom 环境、`@` 别名），
用例位于 `src/tests/**/*.spec.js`，当前覆盖：

- `components/RiskTag.spec.js`：风险等级标签渲染（4 例）
- `stores/user.spec.js`：登录态/角色/持久化（5 例）
- `unit/szz-decisions.spec.js`：SZZ 审核决策的前端裁剪与边界规则（7 例）

## 生产部署（Nginx）

`npm run build` 后的 `dist/` 由 `nginx.conf` 托管：

- `location /api/` 反代 `http://server:8080`（SSE 路径关闭 `proxy_buffering`、
  读超时 600s，保证训练/SZZ 长连接进度推送）；
- 其余路径 `try_files` 回退 `index.html`，适配 history 模式前端路由。

根目录 `docker-compose.yml` 已编排该镜像（服务名 `web`，宿主映射 **8088:80**，
因开发机 5173/80 常被占用）。
