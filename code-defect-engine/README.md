# Code Defect Engine

基于代码特征与大语言模型融合的代码变更缺陷预测 **AI 引擎服务**（FastAPI）。

> 当前阶段为**基础工程**：仅包含服务骨架、统一配置/日志、健康检查与三个返回模拟数据的占位接口，
> **未实现**真实 Git 解析、JIT 特征计算、XGBoost / CodeBERT 推理、SHAP 分析与 LLM 调用。

## 技术栈

Python 3.10 / 3.11 · FastAPI · Uvicorn · Pydantic · NumPy · Pandas · Scikit-learn ·
XGBoost · PyTorch · Transformers · SHAP · GitPython · python-dotenv · pytest

## 目录结构

```text
code-defect-engine/
├── app/
│   ├── api/            # 接口层（health / feature / prediction / explanation）
│   ├── core/           # 配置 config.py、日志 logger.py
│   ├── schemas/        # Pydantic 请求/响应模型
│   ├── git/            # Git 处理（占位，未实现）
│   ├── feature/        # JIT 特征提取（占位，未实现）
│   ├── model/          # 预测模型（占位，未实现）
│   ├── explain/        # SHAP 分析（占位，未实现）
│   └── llm/            # LLM 解释（占位，未实现）
├── tests/
│   └── test_health.py  # 健康检查测试
├── main.py             # FastAPI 入口
├── requirements.txt
├── .env.example
└── README.md
```

## 快速开始

```bash
# 1. 创建并激活虚拟环境（Python 3.10+）
python -m venv .venv
.venv\Scripts\activate        # Windows PowerShell
# source .venv/bin/activate   # macOS / Linux

# 2. 安装依赖
pip install -r requirements.txt
# 基础阶段若仅启动服务/跑测试，可只安装：
# pip install fastapi "uvicorn[standard]" pydantic python-dotenv httpx pytest

# 3. 准备环境变量
copy .env.example .env        # Windows
# cp .env.example .env        # macOS / Linux

# 4. 启动服务
uvicorn main:app --reload --port 8000
```

启动后访问：

- Swagger 文档：<http://localhost:8000/docs>
- 健康检查：<http://localhost:8000/api/engine/health>

## 接口列表（基础阶段）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET  | `/api/engine/health` | 健康检查，返回 `status=UP` |
| POST | `/api/engine/features/extract` | 特征提取（**模拟数据**） |
| POST | `/api/engine/predict` | 缺陷预测（**模拟数据**） |
| POST | `/api/engine/explain` | SHAP + AI 解释（**模拟数据**） |

统一响应结构：

```json
{ "code": 200, "message": "success", "data": { } }
```

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_HOST` | `0.0.0.0` | 监听地址 |
| `APP_PORT` | `8000` | 监听端口 |
| `MODEL_DIR` | `./models` | 模型文件目录（后续阶段使用） |
| `LOG_LEVEL` | `INFO` | 日志级别 |

## 运行测试

```bash
pytest -v
```

日志格式：`时间 | 日志级别 | 模块名称 | 日志内容`。

## CodeBERT Offline Installation（全量微调，严格离线）

微调模块（`app/finetune/` 与 `scripts/`）**不会自动联网下载任何模型**，
分词器 / 主干全部以 `local_files_only=True` 从本地目录加载。

### 1. 手动放置 CodeBERT 权重

把 `microsoft/codebert-base` 的以下文件放到 `models/codebert-base/`：

```
models/codebert-base/
├── config.json
├── pytorch_model.bin        # 或 model.safetensors
├── vocab.json
├── merges.txt
├── tokenizer_config.json
└── special_tokens_map.json
```

缺失时 `scripts/check_model.py` 与训练脚本会直接报错并停止，不会尝试联网。

### 2. 安装 CUDA 版 PyTorch（正式训练的硬性前提）

CPU 版 torch 只能用于数据准备（`prepare_dataset.py`）与单元测试；
正式训练 / 冒烟训练检测不到 CUDA 时会**主动停止，不降级 CPU 假训**。

CUDA 12.6 轮子（以 Python 3.12 / torch 2.14 为例，阿里云镜像）：

```bash
pip uninstall -y torch
pip install https://mirrors.aliyun.com/pytorch-wheels/cu126/torch-2.14.0+cu126-cp312-cp312-win_amd64.whl
pip install PyMySQL   # 微调只读 MySQL 所需
```

另需只读访问 MySQL（连接配置见 `.env.example` 的 `DB_*`）。

### 3. 执行顺序

```bash
python scripts/check_gpu.py        # 1) 确认 CUDA 可用
python scripts/check_model.py      # 2) 校验本地离线模型（离线加载必过）
python scripts/prepare_dataset.py  # 3) 构建数据集（只读 DB + 本地 Git，CPU 可跑）
python scripts/train_codebert.py --smoke   # 4) 少样本 1 epoch 冒烟（需 GPU）
python scripts/train_codebert.py           # 5) 正式全量微调（需 GPU）
python scripts/evaluate_codebert.py        # 6) 测试集评估
python scripts/predict_commit.py --commit-id 123   # 7) 单 commit 推理
```

产物：

- `checkpoints/codebert_defect_best/`、`codebert_defect_last/`（`model.pt` + tokenizer + 配置 + 指标）
- `outputs/codebert_test_metrics.json`、`outputs/codebert_predictions.csv`
- `data/finetune/commit_dataset.json`、`data/finetune/splits.json`

风险等级按缺陷概率划分（阈值入 `.env`）：`[0, 0.30)` LOW、`[0.30, 0.70)` MEDIUM、`[0.70, 1.0]` HIGH。
