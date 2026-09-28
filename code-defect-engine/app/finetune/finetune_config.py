"""CodeBERT 全量微调的集中配置。

设计原则：
    - 所有路径 / 超参 / 阈值均支持环境变量覆盖（.env 与进程环境变量优先）；
    - 严格离线：本模块一旦被导入即把 HF_HUB_OFFLINE / TRANSFORMERS_OFFLINE
      置为 "1"，且模型 / 分词器加载全部显式 local_files_only=True，
      微调过程绝不联网下载任何权重；
    - 本模块只被 app/finetune/* 与 scripts/* 导入，不进入 FastAPI 在线链路，
      因此这里的离线设置不影响上一阶段语义接口的行为；
    - 不修改用户系统全局环境变量，只在当前进程内 setdefault。
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import BASE_DIR

# ---------------------------------------------------------------
# 严格离线（仅对当前进程 setdefault，已存在则尊重用户设置）
# ---------------------------------------------------------------
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


# ---------------------------------------------------------------
# 目录与产物路径（相对引擎工程根）
# ---------------------------------------------------------------
CODEBERT_LOCAL_DIR: Path = Path(
    os.getenv("CODEBERT_LOCAL_PATH", str(BASE_DIR / "models" / "codebert-base"))
)

FINETUNE_DATA_DIR: Path = Path(
    os.getenv("FINETUNE_DATA_DIR", str(BASE_DIR / "data" / "finetune"))
)
DATASET_JSON: Path = FINETUNE_DATA_DIR / "commit_dataset.json"
SPLIT_JSON: Path = FINETUNE_DATA_DIR / "splits.json"

CHECKPOINT_DIR: Path = Path(
    os.getenv("FINETUNE_CKPT_DIR", str(BASE_DIR / "checkpoints"))
)
BEST_CKPT_DIR: Path = CHECKPOINT_DIR / "codebert_defect_best"
LAST_CKPT_DIR: Path = CHECKPOINT_DIR / "codebert_defect_last"

OUTPUT_DIR: Path = Path(
    os.getenv("FINETUNE_OUTPUT_DIR", str(BASE_DIR / "outputs"))
)
TEST_METRICS_JSON: Path = OUTPUT_DIR / "codebert_test_metrics.json"
PREDICTIONS_CSV: Path = OUTPUT_DIR / "codebert_predictions.csv"
LABELING_CANDIDATES_CSV: Path = OUTPUT_DIR / "labeling_candidates.csv"

# 实验结果目录（XGBoost baseline_experiment 已在其中）
RESULTS_DIR: Path = Path(os.getenv("FINETUNE_RESULTS_DIR", str(BASE_DIR / "results")))
EXPERIMENT_SPLIT_JSON: Path = RESULTS_DIR / "experiment_split.json"
SEMANTIC_EXPERIMENT_JSON: Path = RESULTS_DIR / "codebert_semantic_experiment.json"
SEMANTIC_EXPERIMENT_CSV: Path = RESULTS_DIR / "codebert_semantic_experiment.csv"
MODEL_COMPARISON_JSON: Path = RESULTS_DIR / "codebert_model_comparison.json"
MULTISEED_JSON: Path = RESULTS_DIR / "codebert_semantic_multiseed.json"
MULTISEED_CSV: Path = RESULTS_DIR / "codebert_semantic_multiseed.csv"
LABEL_AUDIT_JSON: Path = RESULTS_DIR / "label_audit.json"
LABEL_AUDIT_CSV: Path = RESULTS_DIR / "label_audit.csv"

# Semantic Baseline（Frozen CodeBERT CLS + LR）
SEMANTIC_MODEL_NAME = "CodeBERT Semantic Baseline"
SEMANTIC_MODEL_CODE = "CODEBERT_SEMANTIC_LR"
SEMANTIC_MODEL_TYPE = "SEMANTIC"
SEMANTIC_FRAMEWORK = "Transformers + scikit-learn"
# 冻结向量缓存命名空间（与 Phase1 codebert-base_v1 文本口径区分，互不串用）
SEMANTIC_EMBEDDING_VERSION = "codebert-base-cls-v1"
SEMANTIC_POOLING = "CLS"
SEMANTIC_DIM = 768
# 小样本警告阈值（只提示，不阻止训练）
SMALL_DATASET_THRESHOLD = int(os.getenv("FT_SMALL_DATASET_THRESHOLD", "200"))
# multi-seed 稳定性实验种子（主实验固定 seed=42）
MULTISEED_SEEDS = [42, 52, 62, 72, 82]

# 模型权重文件名（自管 checkpoint 内部布局）
MODEL_WEIGHTS_FILE = "model.pt"
MODEL_HEAD_CONFIG_FILE = "head_config.json"
TRAINING_CONFIG_FILE = "training_config.json"
METRICS_FILE = "metrics.json"
TOKENIZER_DIR_NAME = "tokenizer"

# ---------------------------------------------------------------
# MySQL 只读连接配置（本阶段绝不写库）
# 密码无任何代码默认值，必须由环境变量 / 引擎 .env 提供；
# host / port / user 属非敏感项，保留本地默认。
# ---------------------------------------------------------------
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "code_defect_prediction_db"),
    "charset": "utf8mb4",
    "cursorclass": None,  # 在 data_source 中注入 pymysql.cursors.DictCursor
}

# ---------------------------------------------------------------
# 文本 / Tokenizer
# ---------------------------------------------------------------
MAX_LENGTH = int(os.getenv("CODEBERT_FT_MAX_LENGTH", "512"))
# 单条文本的字符安全上限（约对应 512 token，先按字符预算做"可解释截断"，
# tokenizer 再以 max_length 兜底硬截断，双重保险）
TEXT_MAX_CHARS = int(os.getenv("CODEBERT_FT_TEXT_MAX_CHARS", "20000"))

# ---------------------------------------------------------------
# 数据划分 70 / 15 / 15
# ---------------------------------------------------------------
VAL_RATIO = float(os.getenv("FT_VAL_RATIO", "0.15"))
TEST_RATIO = float(os.getenv("FT_TEST_RATIO", "0.15"))
RANDOM_STATE = int(os.getenv("FT_RANDOM_STATE", "42"))

# ---------------------------------------------------------------
# 风险等级阈值（入配置）：[0,0.30) LOW / [0.30,0.70) MEDIUM / [0.70,1] HIGH
# ---------------------------------------------------------------
RISK_LOW_THRESHOLD = float(os.getenv("RISK_LOW_THRESHOLD", "0.30"))
RISK_HIGH_THRESHOLD = float(os.getenv("RISK_HIGH_THRESHOLD", "0.70"))

# ---------------------------------------------------------------
# Diff 过滤规则：二进制 / 图片 / 构建产物 / 第三方目录不进入训练文本
# ---------------------------------------------------------------
BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tiff",
    ".jar", ".war", ".class", ".pyc", ".pyd", ".so", ".dll", ".exe", ".bin",
    ".zip", ".tar", ".gz", ".bz2", ".7z", ".rar",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".mp3", ".mp4", ".avi", ".mov", ".wav",
    ".woff", ".woff2", ".ttf", ".eot", ".otf",
}

EXCLUDED_PATH_PARTS = {
    "node_modules", "target", "dist", "build", ".git", "__pycache__",
    ".idea", ".vscode", "venv", ".venv", "env",
}


@dataclass
class TrainArgs:
    """训练超参（默认值与任务书一致；scripts 可用 CLI 覆盖）。"""

    epochs: int = int(os.getenv("FT_EPOCHS", "3"))
    learning_rate: float = float(os.getenv("FT_LR", "2e-5"))
    batch_size: int = int(os.getenv("FT_BATCH_SIZE", "8"))
    # 梯度累积：显存不足时用 batch_size=4 + grad_accum_steps=2 等效 batch=8
    grad_accum_steps: int = int(os.getenv("FT_GRAD_ACCUM", "1"))
    weight_decay: float = float(os.getenv("FT_WEIGHT_DECAY", "0.01"))
    warmup_ratio: float = float(os.getenv("FT_WARMUP_RATIO", "0.1"))
    max_grad_norm: float = float(os.getenv("FT_MAX_GRAD_NORM", "1.0"))
    dropout: float = float(os.getenv("FT_DROPOUT", "0.1"))
    seed: int = RANDOM_STATE
    # AMP 混合精度：CUDA 下默认开启，可用 --no-fp16 关闭
    use_amp: bool = field(
        default_factory=lambda: os.getenv("FT_USE_AMP", "1") not in ("0", "false", "False")
    )
    # Early Stopping（按 Val F1，连续 patience 轮无提升即停）；默认关闭，
    # 保持既有训练行为，可用 --early-stopping 或 FT_EARLY_STOPPING=1 开启
    early_stopping: bool = field(
        default_factory=lambda: os.getenv("FT_EARLY_STOPPING", "0") in ("1", "true", "True")
    )
    patience: int = int(os.getenv("FT_ES_PATIENCE", "2"))
    num_labels: int = 2
    max_length: int = MAX_LENGTH

    def as_dict(self) -> dict:
        return {
            "epochs": self.epochs,
            "learning_rate": self.learning_rate,
            "batch_size": self.batch_size,
            "grad_accum_steps": self.grad_accum_steps,
            "weight_decay": self.weight_decay,
            "warmup_ratio": self.warmup_ratio,
            "max_grad_norm": self.max_grad_norm,
            "dropout": self.dropout,
            "seed": self.seed,
            "use_amp": self.use_amp,
            "early_stopping": self.early_stopping,
            "patience": self.patience,
            "num_labels": self.num_labels,
            "max_length": self.max_length,
        }
