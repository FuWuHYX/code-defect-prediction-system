# 基于代码特征与大语言模型融合的代码变更缺陷预测及可解释分析系统

毕业设计项目。系统对 Git 提交（Commit）自动提取 JIT 代码特征与 CodeBERT 语义特征，
经 XGBoost / 逻辑回归融合模型预测变更引入缺陷的概率，并通过 SHAP 与大语言模型（LLM）
给出特征级与自然语言双重可解释分析；同时内置 B-SZZ 缺陷标注流水线，形成
"数据标注 → 训练 → 预测 → 解释 → 回流标注" 的闭环。

## 系统架构

```text
┌──────────────────────────────────────────────────────────────────────┐
│                      浏览器（Vue 3 SPA :5173）                        │
│         Dashboard · Commit 分析 · 缺陷预测 · 可解释分析 ·             │
│         SZZ 标注审核 · 模型管理 · 用户/日志管理                        │
└───────────────────────────────┬──────────────────────────────────────┘
                                 │ JWT (Bearer) / JSON
┌───────────────────────────────▼──────────────────────────────────────┐
│                 code-defect-server（Spring Boot :8080）               │
│  Spring Security + JWT · MyBatis-Plus · 审计切面 · 定时扫描调度       │
│  模型上线门禁 · 数据权限 · Swagger/Knife4j · X-Request-Id 透传        │
└───────────────┬───────────────────────────────────┬──────────────────┘
                │ X-Engine-Token + X-Request-Id     │ JDBC
┌───────────────▼───────────────────────┐   ┌───────▼──────────────────┐
│      code-defect-engine（FastAPI）     │   │   MySQL 8 :3306          │
│      AI 引擎 :8000                     │   │   code_defect_           │
│  Git 解析 · JIT 特征 · CodeBERT ·      │   │   prediction_db          │
│  XGBoost/融合模型 · SHAP · LLM 解释 ·  │   └──────────────────────────┘
│  B-SZZ 标注流水线（PyTorch/sklearn）   │
└───────────────────────────────────────┘
```

| 模块     | 目录                  | 技术栈                                                                                                            | 端口 |
| -------- | --------------------- | ----------------------------------------------------------------------------------------------------------------- | ---- |
| Web 前端 | `code-defect-web/`    | Vue 3 · Vite · Element Plus · ECharts · Pinia · Vue Router · Vitest                                               | 5173 |
| 业务服务 | `code-defect-server/` | Spring Boot 3.4 · Spring Security(JWT) · MyBatis-Plus 3.5 · Java 17 · Maven                                       | 8080 |
| AI 引擎  | `code-defect-engine/` | FastAPI · XGBoost · PyTorch · Transformers(CodeBERT) · SHAP · GitPython · Python 3.10+                            | 8000 |
| 数据库   | —                     | MySQL 8（库名 `code_defect_prediction_db`，初始化脚本 `code_defect_prediction_db/code_defect_prediction_db.sql`） | 3306 |

## 目录说明

```text
code-defect-prediction-system/
├── code-defect-web/          # 前端工程
├── code-defect-server/       # Spring Boot 业务服务
├── code-defect-engine/       # FastAPI AI 引擎（详见该目录 README）
├── code_defect_prediction_db/
│   ├── code_defect_prediction_db.sql        # 结构 + 种子账号/模型记录（干净起点）
│   └── code_defect_prediction_db_demo.sql   # 完整演示快照（项目/500 Commit/预测/SHAP/标签）
├── docs/
│   └── REPRODUCIBILITY.md                   # 演示机冷机部署核查清单
└── start-dev.ps1             # Windows 本地一键启动三端（自动注入内部令牌）
```

## 环境要求

- JDK 17、Maven Wrapper 自带（无需单独安装 Maven）
- Node.js 20+（Vitest 锁 4.x，不兼容 Node 22 以下的 Vitest 5）
- Python 3.10+（推荐 3.12）；CodeBERT 全量微调需 CUDA 版 PyTorch，推理/测试可用 CPU
- MySQL 8
- 首次加载 CodeBERT 需联网（默认 HuggingFace 国内镜像 hf-mirror.com）

## 启动顺序（本地开发）

1. **初始化数据库**（二选一）：
   - 答辩演示推荐导入**完整快照**（自带建库语句，含 1 个项目、500 Commit、预测与标签数据）：
     `mysql -uroot -p < code_defect_prediction_db/code_defect_prediction_db_demo.sql`
   - 或导入干净结构 + 种子：`code_defect_prediction_db/code_defect_prediction_db.sql`，
     之后在页面创建项目并同步仓库。

   冷机迁移的完整资产核查（含 `models/` 等非 Git 文件拷贝清单）见
   [docs/REPRODUCIBILITY.md](docs/REPRODUCIBILITY.md)。

2. **配置引擎**：`Copy-Item code-defect-engine/.env.example code-defect-engine/.env`，
   按需填写 `ENGINE_INTERNAL_TOKEN`、`DB_PASSWORD`、`LLM_API_KEY`。
3. **配置服务端**：`Copy-Item code-defect-server/.env.example code-defect-server/.env`，
   填写 `JWT_SECRET`（≥32 字节）、`DB_PASSWORD`，并让 `ENGINE_INTERNAL_TOKEN`
   与引擎侧完全一致。
4. **前端依赖**（首次）：`cd code-defect-web; npm install --legacy-peer-deps`。
5. **一键启动脚本的本地令牌**（首次）：
   `Copy-Item .env.local.example .env.local`，把 `ENGINE_INTERNAL_TOKEN`
   填成与第 2、3 步相同的值（`.env.local` 不入库，也可用同名系统环境变量覆盖）。
6. **一键启动**（仓库根目录，PowerShell）：

   ```powershell
   .\start-dev.ps1            # 同启 engine / web / server（自动注入内部令牌）
   .\start-dev.ps1 server     # 也可单独启动 server / engine / web
   ```

   引擎首次启动会在 `code-defect-engine/models/` 查找训练产物；如该目录缺失，
   请见下文「模型与数据复现」。

访问地址：

- 前端：<http://localhost:5173>
- Server Swagger UI：<http://localhost:8080/swagger-ui.html> ；Knife4j：<http://localhost:8080/doc.html>
- Engine Swagger：<http://localhost:8000/docs>

## 演示账号

| 角色     | 用户名     | 密码     | 权限说明                                         |
| -------- | ---------- | -------- | ------------------------------------------------ |
| 管理员   | `admin`    | `123456` | 全部功能，含模型激活、用户管理、SZZ 审核         |
| 普通用户 | `testuser` | `123456` | 预测/解释等常规功能；访问 `/api/szz/**` 返回 403 |

> 演示数据基于引擎克隆的 `spring-petclinic` 仓库标注与训练。

## 测试命令（三层回归）

```powershell
# 引擎：450 个 pytest 用例
cd code-defect-engine
.\.venv\Scripts\python.exe -m pytest -q

# 服务端：JUnit 全量（含鉴权/403 集成测试、SQL 测试）
cd code-defect-server
.\mvnw.cmd -q test

# 前端：Vitest 单元测试 + 构建
cd code-defect-web
npm run test
npm run build
```

## 核心业务链路

1. **缺陷预测**：项目同步 Git → 解析 Commit/Diff → 提取 JIT 特征 + CodeBERT 语义 →
   融合模型输出概率 → Dashboard/预测页展示风险等级。
2. **可解释分析**：SHAP 输出特征贡献（局部 + 全局汇总）→ LLM 结合 Top-N 特征与
   Diff 生成六段式中文风险解释（结果缓存，可强制刷新）。
3. **SZZ 标注闭环**：选择项目与时间窗运行 B-SZZ（支持重命名感知）→ 分页查看候选与
   blame 证据 → 人工接受/驳回（可填备注）→ 决策写回标签，供后续训练使用。
4. **模型上线门禁**：训练完成后激活需满足 F1 / ROC-AUC / 训练样本数下限，
   不达标时接口返回 412 与风险清单，需管理员强制确认方可激活。

## 模型与数据复现（演示机迁移）

- 数据库：导入仓库内 SQL 即可获得结构、演示账号与历史数据。
- 融合数据集：`code-defect-engine/data/fusion/fusion_dataset.npz` 随仓库提供。
- 模型产物：`code-defect-engine/models/`（含约 475 MB 的 `codebert-base`）**不入库**，
  迁移演示机时请从开发机整体拷贝该目录；缺失 CodeBERT 时引擎会自动从镜像重新下载，
  融合/XGBoost 产物可用 `code-defect-engine/scripts/` 下脚本重建
  （`prepare_dataset.py`、`run_final_fusion.py` 等）。

## 安全约定

- Server ↔ Engine 使用共享内部令牌（`X-Engine-Token`），前端不可见；全链路用
  `X-Request-Id` 串联日志。
- JWT 密钥、数据库密码、LLM Key 仅从各自 `.env` / 环境变量读取，代码与仓库不保留明文。
- 引擎 Git 操作默认禁用本地路径并限定 http/https，LLM 输入做提示注入防护。
