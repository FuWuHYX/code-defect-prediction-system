# code-defect-server

《基于代码特征与大语言模型融合的代码变更缺陷预测及可解释分析系统》的**业务后端**：
基于 Spring Boot 3 的 REST 服务，对上为 Vue 前端提供统一 JSON 接口与 JWT 鉴权，
对内通过 `X-Engine-Token` 调用 Python AI 引擎（code-defect-engine，:8000）完成
仓库解析、特征提取、融合模型预测、SHAP/LLM 解释与 B-SZZ 缺陷标注。

- 端口：`8080`
- 接口前缀：`/api/**`（无 context-path）
- 接口文档：<http://localhost:8080/swagger-ui.html> ｜ Knife4j：<http://localhost:8080/doc.html>
- 上游：MySQL 8（库名 `code_defect_prediction_db`）、code-defect-engine:8000

## 技术栈

| 分类 | 选型 | 版本 |
| --- | --- | --- |
| 语言 / 运行时 | Java | **17**（`pom.xml` 锁定，非 21） |
| 框架 | Spring Boot | 3.4.13（Spring Framework 6.2） |
| 安全 | Spring Security + JJWT（无状态 JWT） | jjwt 0.12.6 |
| ORM | MyBatis-Plus（spring-boot3 starter） | 3.5.5 |
| 数据库 | MySQL | 8.x（mysql-connector-j） |
| 接口文档 | springdoc-openapi + Knife4j | 2.8.9 / 4.5.0（`knife4j.enable=false`，仅用 /doc.html 静态页） |
| 工具 | Hutool、Lombok | 5.8.47 |
| 测试 | JUnit 5 + Spring Boot Test + Mockito | spring-boot-starter-test |
| 构建 | Maven Wrapper（mvnw，无需本机预装 Maven） | — |

## 目录结构

```
code-defect-server/
├── pom.xml
├── mvnw / mvnw.cmd                 # Maven Wrapper
├── .env.example                    # 环境变量模板（复制为 .env，.env 不入库）
├── Dockerfile                      # 多阶段构建：maven 构建 → jre 运行
└── src/
    ├── main/
    │   ├── resources/
    │   │   └── application.yml     # 仅放非敏感配置；密码/密钥走环境变量
    │   └── java/com/codedefect/server/
    │       ├── CodeDefectServerApplication.java
    │       ├── common/             # Result / PageResult 统一响应包装
    │       ├── config/             # Security、MyBatis-Plus、RestClient、WebMvc、文档、请求ID
    │       ├── security/           # JwtUtil/JwtAuthFilter、LoginUser、DataScopeService、密码策略
    │       ├── controller/         # 16 个 REST 控制器
    │       ├── service/ + impl/    # 业务接口与实现
    │       ├── client/             # 12 个 Engine*Client：调用 FastAPI 的 HTTP 客户端
    │       ├── entity/ mapper/     # MyBatis-Plus 实体与 Mapper（11 张 DDL 表）
    │       ├── dto/ vo/            # 请求 DTO（含 Bean Validation）与出参 VO
    │       ├── audit/              # @OperationLog + AOP 切面，操作审计落 sys_operation_log
    │       ├── scan/               # 定时/手动全量扫描（调度配置、进度总线、快照）
    │       └── exception/          # BusinessException + GlobalExceptionHandler
    └── test/java/.../system/       # 集成测试（真实 HTTP + Security 过滤链）
```

## 环境准备

1. JDK 17（`JAVA_HOME` 指向 17）；Maven 无需预装，使用仓库内 `mvnw.cmd`。
2. MySQL 8 已启动并导入库结构：

   ```powershell
   # 答辩演示推荐完整快照（自带建库语句，含项目/Commit/预测/标签业务数据）
   mysql -uroot -p < ..\code_defect_prediction_db\code_defect_prediction_db_demo.sql
   # 或仅结构 + 种子账号
   mysql -uroot -p < ..\code_defect_prediction_db\code_defect_prediction_db.sql
   ```

3. 配置环境变量（二选一）：复制 `.env.example` 为 `.env` 并填写，或设置同名系统环境变量。
   仓库根 `start-dev.ps1` 会从根目录 `.env.local` 自动注入 `ENGINE_INTERNAL_TOKEN`。

   | 变量 | 必填 | 说明 |
   | --- | --- | --- |
   | `DB_HOST` / `DB_PORT` / `DB_NAME` | 否 | 默认 `localhost:3306/code_defect_prediction_db` |
   | `DB_USERNAME` / `DB_PASSWORD` | 密码必填 | 默认用户 `root`；配置中不保留任何默认密码 |
   | `JWT_SECRET` | 是 | JWT 签名密钥，建议 ≥32 字节随机串；更换后全部旧 Token 失效 |
   | `JWT_EXPIRATION` | 否 | Token 有效期毫秒，默认 86400000（24h） |
   | `ENGINE_BASE_URL` | 否 | 默认 `http://localhost:8000`，容器网络内为 `http://engine:8000` |
   | `ENGINE_INTERNAL_TOKEN` | 是 | 调引擎 `/internal/**` 的共享令牌，必须与引擎侧完全一致 |
   | `ENGINE_MODEL_DIR` | 否 | 校验 `model_info.file_path` 相对路径时使用的模型根目录 |
   | `APP_SCAN_ENABLED` / `APP_SCAN_CRON` | 否 | 定时扫描开关（默认 true，每日 02:00）与 cron |

## 启动与测试

```powershell
# 推荐：在仓库根目录用一键脚本（同启 engine / web / server）
..\start-dev.ps1 server

# 或在本目录单独启动
.\mvnw.cmd spring-boot:run

# 全量测试（当前基线 149 个 @Test，全部通过）
.\mvnw.cmd -q test

# 单个测试类
.\mvnw.cmd -q -Dtest=AuthSecurityIntegrationTest test

# 打包（跳过测试）
.\mvnw.cmd clean package -DskipTests
```

> `EngineLiveLinkIntegrationTest` 探测不到 localhost:8000 时会自动 Assumptions 跳过，
> 因此引擎未启动也不影响 `mvn test`；需要联调时先起引擎再跑该类。

## 接口总览

所有接口返回统一结构 `Result{ code, message, data }`：业务成功 `code=200`；
业务失败一般为 **HTTP 200 + body.code 非 200**（前端拦截器据此归一化），
鉴权失败（401/403）与参数校验（400）返回真实 HTTP 状态码。

| 模块 | 路径（主要） | 权限 |
| --- | --- | --- |
| 认证 | `POST /api/auth/login`、`/register`、`/logout`、`GET /me`、`/check-username` | 登录/注册公开 |
| 系统 | `GET /api/system/health`、`/engine-health` | 公开 |
| 用户 | `GET/POST/PUT/DELETE /api/users/**`、`PUT /{id}/status` | 仅 ADMIN |
| 个人中心 | `/api/users/profile`、`/password`、`/avatar` | 登录用户 |
| 项目 | `/api/projects` CRUD、`POST /{id}/sync`、`POST /{id}/scan` | 登录 + 数据归属（USER 仅本人项目，ADMIN 全量） |
| Commit | `GET /api/projects/{projectId}/commits`、`POST .../commits/parse` | 登录 + 数据归属 |
| Commit 详情 | `GET /api/commits/{id}`、`POST /api/commits/{id}/diff/parse`、`GET /api/commit-files/{id}` | 登录 + 数据归属 |
| 特征 | `POST/GET /api/commits/{commitId}/features(/extract)` | 登录 + 数据归属 |
| 预测 | `POST /api/predictions/{commitId}`、`GET` 同路径 | 登录 + 数据归属 |
| 解释 | `GET /api/predictions/{commitId}/shap`、`POST /api/predictions/{commitId}/explanation` | 登录 + 数据归属 |
| 模型 | `/api/models` 查询；`/train`、`/compare`、`/semantic/train`、`/fusion/train`、`/{id}/activate|enable|disable`、`DELETE /{id}` | 查询登录可用；写操作仅 ADMIN |
| SZZ 标注 | `POST /api/szz/tasks`、`/apply`，`GET /tasks/active`、`/runs`、`/candidates`、`/labels/stats` | 仅 ADMIN |
| 标签 | `GET /api/labels/stats`、`POST /api/labels/cleanup-temporary` | 查询登录；清理仅 ADMIN |
| 分析任务 | `GET /api/analysis-tasks`、`/{id}`、`GET /{id}/events`（SSE） | 登录（SSE 用 query token 鉴权） |
| 分析结果 | `GET /api/analysis/confusion`、`/global-shap` | 登录 |
| Dashboard | `GET /api/dashboard/overview`、`/prediction-trend`、`/high-risk-commits` | 登录 |
| 扫描 | `POST /api/scan/run`（跨用户全量批处理） | 仅 ADMIN |
| 操作日志 | `GET /api/operation-logs`、`/export` | 登录（ADMIN 全部，USER 仅本人） |

## 安全设计

- **JWT 无状态**：不服务端存 Session；`JwtAuthFilter` 每请求校验签名/过期，
  并按 uid 实时查 `sys_user`，用户被禁用或逻辑删除后旧 Token 立即 401。
- **两级鉴权**：URL 级角色规则在 `SecurityConfig`（ADMIN/USER），
  数据行级归属在 `DataScopeService`（ADMIN 全量，USER 仅能访问自己 `created_by` 的项目及其 Commit）。
- **密码**：BCrypt 哈希存储；注册/改密走密码强度策略（`PasswordPolicy`）。
- **审计**：`@OperationLog` 注解 + `OperationLogAspect` 切面记录操作人、模块、
  请求参数、耗时、归属项目与成功/失败，落 `sys_operation_log`。
- **引擎令牌**：调引擎内部接口统一由 `Engine*Client` 加 `X-Engine-Token`，
  令牌仅存在于环境变量/`.env`，对前端不可见。
- **上传文件**：头像存服务工作目录 `uploads/`，通过 `/uploads/**` 静态映射访问。

## 与 AI 引擎的边界

`client/` 下 12 个客户端按引擎域拆分（Repository / Commit / Diff / Feature /
Prediction / Model / Semantic / FusionTrain / Explanation / Szz / Analysis），
长任务（训练、SZZ 分析）引擎侧异步执行，本服务通过任务 ID 轮询或 SSE 向前端推送进度。
引擎不可用时健康检查降级为 DOWN，预测/训练等接口返回业务错误而非 500 白页。

## 数据库

初始化 DDL（`code_defect_prediction_db.sql`）含 **11 张表**，本服务有对应实体/Mapper：
`sys_user`、`project`、`commit_info`、`commit_file`、`feature_data`、
`model_info`、`prediction_result`、`shap_result`、`analysis_task`、
`sys_operation_log`、`szz_review_decision`（SZZ 人工审核决策，无物理外键，
仅唯一键 `(project_id, commit_id)`）。

另有第 12 张 **`external_dataset_sample`**（外部公开数据集 MOJ_SDP 留档）由 Python 引擎
导入脚本 `CREATE TABLE IF NOT EXISTS` 自动建立，**本服务无实体、不读写、不进 Final Fusion
训练宇宙**，删除也不影响线上功能。

主干关系：`sys_user ─< project ─< commit_info ─< commit_file / feature_data /
prediction_result(>─ model_info RESTRICT) ─< shap_result`；`analysis_task`、
`sys_operation_log` 为旁路表。统一下划线命名、`is_deleted` 逻辑删除（MyBatis-Plus
全局配置）、`create_time/update_time` 自动维护。缺陷标签的唯一权威来源是
`commit_info.defect_label`（1 缺陷 / 0 干净 / NULL 未标注）与 `label_source`
（SZZ / MANUAL / DATASET）。

## 服务控制台 Manager（:8123）

本服务的本地进程由独立的 Manager（`code-defect-engine/manager/manager.py`）负责
启动 / 停止 / 重启与健康探测，Manager 不属于本进程、也不经本服务鉴权。其健康判定优先
访问本服务的 `GET /actuator/health`（回退 `/api/system/health`），返回 HTTP 200 + UP
才标记 RUNNING；重启示例：`Invoke-RestMethod http://127.0.0.1:8123/restart/spring-boot -Method POST`，
再轮询 `GET /operations/{id}` 查看异步进度。

## 容器化

根目录 `docker-compose.yml` 提供 mysql + engine + server + web 一键编排；
本模块 `Dockerfile` 为多阶段构建（maven:3.9-eclipse-temurin-17 构建，17-jre 运行）。
基础镜像源可用 `--build-arg REGISTRY=<mirror>/library` 覆盖，无需修改本机 Docker 配置。
