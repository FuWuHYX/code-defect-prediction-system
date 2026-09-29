# Code Defect Engine

基于代码特征与大语言模型融合的代码变更缺陷预测 **AI 引擎服务**（FastAPI）。
本服务是三层架构中的算法层：向上对 Spring Boot 业务服务（code-defect-server）提供 Git 解析、JIT 缺陷特征、
XGBoost / CodeBERT / 融合模型推理、SHAP 可解释分析、LLM 风险解释与 SZZ 缺陷标注等 HTTP 接口。

## 技术栈

Python 3.10+（开发环境 3.12） · FastAPI · Uvicorn · Pydantic v2 · NumPy · Pandas ·
scikit-learn · XGBoost · PyTorch · Transformers（microsoft/codebert-base）· SHAP ·
GitPython · PyMySQL · python-dotenv · pytest

## 目录结构

```text
code-defect-engine/
├── app/
│   ├── api/              # 接口层（17 个路由模块，见下方接口总览）
│   ├── core/             # 统一配置 config.py、结构化日志/请求ID logger.py
│   ├── git/              # Git 仓库 clone/pull、Commit 历史与 Diff 解析（协议/域名白名单、超时）
│   ├── feature/          # JIT 缺陷特征：代码规模/复杂度/修改行为/历史特征
│   ├── model/            # XGBoost 训练、模型评估、结果导出
│   ├── semantic/         # CodeBERT 语义编码（本地缓存、批处理）与语义基线 LR
│   ├── fusion/           # 特征拼接、融合模型（XGBoost / LR）训练与在线预测
│   ├── explain/          # SHAP 可解释分析
│   ├── llm/              # LLM 风险解释（OpenAI 兼容协议、JSON 约束、缓存、提示注入防护）
│   ├── szz/              # B-SZZ 缺陷标注流水线（blame -M、置信度、人工审核闭环、Web 存储）
│   ├── dataset/          # 数据集构建
│   ├── dataset_versioning/  # 数据集版本化：去重、切分清单
│   ├── finetune/         # CodeBERT 微调：多随机种子、断点续训、指标评估
│   ├── retrain/          # Final Fusion 最终重训（统一数据、最终切分、模型对比）
│   ├── incremental/      # 增量训练（增量数据、增量评估）
│   ├── data_collection/  # 项目采集、外部数据集导入、负样本候选
│   ├── training/         # 后台训练任务状态管理 + 任务文件保留期清理
│   └── schemas/          # Pydantic 请求/响应模型
├── scripts/              # 离线脚本：采集/建集/SZZ/训练/评估/预测（22 个）
├── tests/                # pytest 测试（450 个用例）
├── data/
│   ├── projects.yaml     # 待采集项目配置
│   └── fusion/           # 融合数据集（fusion_dataset.npz，随仓库提供）
├── models/               # 训练产物（.joblib/.json/.pkl + codebert-base，不入库，见下文）
├── results/              # 实验结果与后台任务文件（自动保留期清理）
├── repositories/         # 克隆的 Git 仓库（不入库）
├── main.py               # FastAPI 入口（鉴权/请求ID/CORS 中间件）
├── requirements.txt
└── .env.example
```

## 快速开始

```powershell
# 1. 创建并激活虚拟环境（Python 3.10+）
python -m venv .venv
.\.venv\Scripts\activate

# 2. 安装依赖
pip install -r requirements.txt
# 全量微调 CodeBERT 必须使用 CUDA 版 torch（requirements.txt 注释中有镜像轮子地址），
# CPU 版 torch 可运行服务、预测与全部单元测试。

# 3. 准备环境变量
Copy-Item .env.example .env   # 按需填入 ENGINE_INTERNAL_TOKEN / LLM_API_KEY / DB_PASSWORD

# 4. 启动服务（:8000）
python main.py
```

启动后访问：

- Swagger 文档：<http://localhost:8000/docs>（`ENGINE_DOCS_ENABLED=false` 可关闭）
- 健康检查：<http://localhost:8000/api/engine/health>

## 接口总览

业务接口统一前缀 `/api/engine`，由 code-defect-server 携带 `X-Engine-Token` 调用；
Web 化长任务接口位于 `/internal` 前缀（同样受内部令牌保护）。

| 模块 | 方法与路径 | 说明 |
|---|---|---|
| 健康检查 | GET `/health` | 存活状态（免鉴权） |
| 仓库同步 | POST `/repository/sync` | Git Clone / Pull（http/https 协议白名单、域名白名单、超时控制） |
| Commit | POST `/commits/parse`、`/commits/diff` | 提交历史解析、修改文件与 Diff 解析 |
| 特征提取 | POST `/features/extract` | JIT 代码特征（规模/复杂度/修改行为/历史） |
| 语义特征 | POST `/semantic/extract`、`/semantic/train` | CodeBERT 编码与语义基线训练 |
| 模型训练 | POST `/models/train` | XGBoost 训练 |
| 缺陷预测 | POST `/predict`、`/predict/{commit_id}` | 在线预测；后者为 Final Fusion + SHAP |
| 可解释 | POST `/explain/{commit_id}` | LLM 六段式风险解释（Top-N SHAP 上下文，JSON 约束） |
| 实验结果 | POST `/results/export` | 实验指标导出 |
| 训练状态 | GET `/training/tasks[/{task_id}]` | 后台训练任务查询 |
| 模型分析 | GET `/internal/analysis/confusion`、`/global-shap` | 阈值-混淆矩阵模拟、全局 SHAP 汇总（只读） |
| 融合训练 | POST `/internal/fusion/train` 等 | Final Fusion 后台训练与任务查询 |
| SZZ 标注 | POST `/internal/szz/tasks`、GET `/szz/tasks/active`、`/runs`、`/candidates`、POST `/szz/apply` | B-SZZ 分析、活动任务接续、分页候选+证据、人工审核写回 |
| 标签 | GET `/internal/labels/stats` | 标签计数与来源分布 |

**响应约定**：统一返回 `{code, message, data}`；业务失败通常为 HTTP 200 + 非 200 `code`，
参数校验错误为 422，内部令牌错误为真 401。

## 核心能力

1. **JIT 缺陷特征**：变更规模、圈复杂度、修改子系统数、开发者经验、距上次修改时间等。
2. **双通道模型**：XGBoost（代码特征）+ CodeBERT（提交语义），Final Fusion 拼接后由
   XGBoost / LR 融合输出缺陷概率。
3. **SHAP 可解释**：单 Commit 局部特征贡献 + 全局平均绝对贡献汇总。
4. **LLM 风险解释**：OpenAI 兼容协议（DeepSeek/通义/Kimi/OpenAI 可切换），低温 JSON 输出、
   Diff 长度裁剪、结果缓存、提示注入防护；768 维语义向量不逐维发送，仅送 Top-N JIT 特征。
5. **B-SZZ 标注闭环**：`git blame -M` 感知重命名、置信度评分、证据分页（证据条数可调）、
   活动任务接续、运行历史、人工接受/驳回决策写回标签（单次上限 500 条，备注 ≤500 字）。
6. **训练工程**：数据集版本化（去重/切分清单）、多随机种子、断点续训、增量训练、模型对比。

## 模型与数据产物（演示机迁移必读）

- `models/` 与 `.cache/`、`repositories/` **不入库**（见 `.gitignore`），包含：
  - 融合/XGBoost/LR 训练产物（`final-fusion-*`、`xgboost-*`、`codebert-semantic-lr_*`）；
  - `models/codebert-base/`（约 475 MB，CodeBERT 权重与词表）。
  迁移到演示机时需**整体拷贝 `models/` 目录**；缺失时代码会尝试经 HuggingFace 镜像
  （`HF_ENDPOINT`，默认 `https://hf-mirror.com`）重新下载 codebert-base。
- `data/fusion/fusion_dataset.npz`（约 0.4 MB）随仓库提供；重建可运行
  `scripts/run_final_fusion.py` / `scripts/prepare_dataset.py`。
- MySQL 为只读数据源（标签等），连接信息见 `.env`。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

覆盖：API 契约、Git 安全（协议/路径）、SZZ 规则与审核、LLM 解释与提示注入、
数据集切分/版本化、融合训练/预测、断点续训、引擎鉴权等，共 450 个用例。

## 安全设计

- **内部鉴权**：`ENGINE_INTERNAL_TOKEN` 非空时，除健康检查/文档外所有接口必须携带
  正确的 `X-Engine-Token`；token 不写日志、不设代码默认值。
- **链路追踪**：透传或生成 `X-Request-Id`，写入日志上下文并在响应头回写，与 Server 侧串联。
- **CORS 白名单**：仅放行 `ENGINE_ALLOWED_ORIGINS` 配置的来源，不使用 `*` + credentials。
- **Git 安全**：默认禁止 `file://` 与本地绝对路径（`ENGINE_ALLOW_LOCAL_REPO_URLS`），
  可选域名白名单，所有 Git 操作带超时。
- **LLM 防护**：Key 仅从环境变量读取；提示注入用例有专项测试。
