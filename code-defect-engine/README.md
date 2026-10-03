# Code Defect Engine

基于代码特征与大语言模型融合的代码变更缺陷预测 **AI 引擎服务**（FastAPI）。
本服务是三层架构中的算法层：向上对 Spring Boot 业务服务（code-defect-server）提供 Git 解析、JIT 缺陷特征、
XGBoost / CodeBERT / 融合模型推理、SHAP 可解释分析、LLM 风险解释与 SZZ 缺陷标注等 HTTP 接口。

## 技术栈

Python 3.10+（开发环境 3.12） · FastAPI · Uvicorn · Pydantic v2 · NumPy · Pandas ·
scikit-learn · XGBoost · PyTorch · Transformers（microsoft/codebert-base）· SHAP ·
GitPython · PyMySQL · PyYAML（项目/爬虫配置）· python-dotenv · pytest

## 目录结构

```text
code-defect-engine/
├── app/
│   ├── api/              # 接口层（14 个 *_api.py 路由模块，见下方接口总览）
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
├── manager/              # 独立服务控制台 Manager(:8123)：启停 8080/8000（FastAPI+psutil，见下文）
├── scripts/              # 离线脚本：爬虫/采集/SZZ/负样本/建集/训练/评估/预测（28 个，见下方脚本一览）
├── tests/                # pytest 测试（32 个文件，约 390 个测试函数）
├── data/
│   ├── projects.yaml     # 正式待采集项目配置（爬虫 --merge 写入此文件）
│   ├── projects.crawled*.yaml  # GitHub 爬虫产出的批次配置（gitignore）
│   ├── embeddings/       # CodeBERT 768 维向量逐提交缓存（重建数据集时增量续算）
│   ├── fusion/           # 融合数据集 fusion_dataset.npz（15 JIT + 768 语义 = 783 维）
│   └── external/         # 外部数据集原始 CSV/JSON（如 MOJ_SDP，仅留档与外部基线实验）
├── models/               # 训练产物（.joblib/.json/.pkl + codebert-base，不入库，见下文）
├── results/              # 实验结果、审核 CSV 与后台任务文件（自动保留期清理）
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
- `data/fusion/fusion_dataset.npz`：融合训练数据集，**783 维 = 15 维 JIT + 768 维
  CodeBERT**，按固定 70/15/15（seed=42）切分；随仓库提供一份初始集，扩样本后用
  `scripts/run_final_retrain.py --skip-finetune` 重建（向量逐提交缓存于 `data/embeddings/`，
  中断可续）。当前迭代为 10,621 个已标注样本（正 2,656 / 负 7,965）。
- MySQL 为只读数据源（标签等），连接信息见 `.env`；训练宇宙唯一定义
  `commit_info.defect_label IN (0,1)`，外部表 `external_dataset_sample` 不参与。
- **版本纪律**：`run_final_fusion.py` 产出 LR + XGBoost 两候选并写 `model_info`，
  版本号取「磁盘文件版本 / 库内版本」最大值 +1，**只递增、绝不覆盖**；训练≠上线，
  需在前端模型管理手动「设为激活」（解析器只认 `FINAL_FUSION_*` 的默认模型）。
  当前线上为 Final Fusion-XGBoost v3（测试集 ROC-AUC≈0.872 / PR-AUC≈0.800 / F1≈0.696）。

## 离线脚本一览（scripts/，28 个）

均可用引擎虚拟环境直接运行（仓库根执行示例）：
`.\code-defect-engine\.venv\Scripts\python.exe -X utf8 code-defect-engine\scripts\<name>.py`

| 分组 | 脚本 | 用途 |
| --- | --- | --- |
| 项目发现/采集 | `crawl_github_projects.py` | GitHub Search API 批量发现仓库生成 YAML（`--merge` 并入 projects.yaml，支持 `GITHUB_TOKEN`） |
|  | `collect_projects.py` | 按 YAML clone→解析 Commit/Diff→15 维 JIT 特征，幂等断点续采，不写标签（`--only` 单项目） |
| SZZ 标注 | `run_szz.py` / `run_szz_batch.py` | 单项目 / 批量 B-SZZ，产出候选（CLI 只出文件不写库） |
|  | `enrich_szz_review.py` / `import_szz_review.py` | 丰富 blame 证据；把人工 ACCEPT 的候选回写 `defect_label=1` |
|  | `export_labeling_candidates.py` | 导出标注候选 |
| 负样本 | `export_negative_candidates.py` | 按规则筛干净提交，导出待人工审核 CSV（不自动标 0） |
|  | `import_negative_candidates.py` | 读 CSV 中 `CONFIRMED` 行，dry-run/`--apply` 写 `defect_label=0`（带 IS NULL 保护） |
| 盘点 | `audit_labels.py` | 只读统计各项目正负标签、来源分布与未标注量 |
| 数据集/重训 | `prepare_dataset.py` / `build_dataset.py` | 早期数据集准备/构建 |
|  | `run_final_retrain.py` | 统一宇宙 + 固定切分 + CodeBERT 编码 → 783 维 npz（`--skip-finetune` 跳过 GPU 微调） |
| 训练 | `train.py` | 15 维 JIT XGBoost 基线训练 |
|  | `train_semantic_baseline.py` / `train_codebert.py` / `run_multiseed.py` | 语义 LR / CodeBERT 微调 / 多种子 |
|  | `run_final_fusion.py` | Final Fusion（LR + XGBoost）训练并登记 `model_info`，版本自增 |
|  | `train_incremental.py` | 增量训练与评估 |
| 评估/预测 | `evaluate_codebert.py` / `check_model.py` / `check_gpu.py` | 模型评估、产物体检、GPU/CUDA 探测 |
|  | `predict_commit.py` / `predict_fusion.py` | 命令行单提交预测 / 融合预测 |
| 外部基线 | `convert_moj_sdp_dataset.py` / `import_external_dataset.py` | MOJ_SDP CSV→JSON 转换、导入独立表（不进训练宇宙） |
|  | `run_external_jit_baseline.py` | 纯 JIT 外部基线对照（LOPO 等，不写 model_info） |
| LLM | `warmup_llm.py` | 预热/自检 LLM 解释通道 |

> Web 端等价能力：SZZ 审核在前端项目详情面板完成（决策落 `szz_review_decision`，
> 接受后写回 `commit_info`）；Final Fusion 训练在模型管理页触发，经 Server 调
> 引擎 `POST /internal/fusion/train`（强制要求库内同时存在正负标签）。

## 服务控制台 Manager（manager/，:8123）

`manager/manager.py` 是与 AI 服务**完全独立**的轻量 FastAPI（仅依赖 fastapi/uvicorn/psutil，
见 `manager/requirements.txt`），唯一职责是启动 / 停止 / 健康探测 Spring Boot(8080)
与本引擎(8000)，从而在两个业务服务都停止时仍能被前端重新拉起：

- 启动：`python code-defect-engine/manager/manager.py`，或由前端 `npm run dev`
  的 `start-manager.mjs` 自动自举；默认端口 8123，占用自动顺延并写根 `.manager-runtime.json`。
- 七态健康机、异步 `operationId`、进程树身份校验（不会误杀占用端口的无关程序如 Nahimic）、
  Windows 下 CTRL_BREAK 优雅停止。
- 常用接口：`GET /status`、`POST /start|/stop|/restart[/{key}]`、`GET /operations/{id}`。
- Manager 不 import 本引擎的 `app/` 业务代码，二者无运行时耦合。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

覆盖：API 契约、Git 安全（协议/路径）、SZZ 规则与审核、LLM 解释与提示注入、
数据集切分/版本化、融合训练/预测、最终重训、断点续训、引擎鉴权等；
当前 32 个测试文件、约 390 个测试函数。

## 安全设计

- **内部鉴权**：`ENGINE_INTERNAL_TOKEN` 非空时，除健康检查/文档外所有接口必须携带
  正确的 `X-Engine-Token`；token 不写日志、不设代码默认值。
- **链路追踪**：透传或生成 `X-Request-Id`，写入日志上下文并在响应头回写，与 Server 侧串联。
- **CORS 白名单**：仅放行 `ENGINE_ALLOWED_ORIGINS` 配置的来源，不使用 `*` + credentials。
- **Git 安全**：默认禁止 `file://` 与本地绝对路径（`ENGINE_ALLOW_LOCAL_REPO_URLS`），
  可选域名白名单，所有 Git 操作带超时。
- **LLM 防护**：Key 仅从环境变量读取；提示注入用例有专项测试。
