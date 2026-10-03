"""统一配置模块。

从项目根目录的 .env 文件读取配置（不存在时使用默认值），
当前阶段包含：APP_HOST / APP_PORT / MODEL_DIR / LOG_LEVEL
/ CodeBERT 语义模型相关配置。

注意：Hugging Face 缓存相关环境变量必须在 import transformers / torch 之前
写入 os.environ（本模块在应用启动最早期被导入，且语义模块内部全部采用延迟
导入），因此 CODEBERT_CACHE_DIR 才能真正决定模型下载位置，做到不重复下载。
"""

import os
from pathlib import Path
from typing import List

from dotenv import load_dotenv

# 项目根目录（app/core/config.py 向上三级）
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# 加载 .env（文件不存在时不会报错）
load_dotenv(BASE_DIR / ".env")

# CodeBERT / HuggingFace 本地缓存目录（模型数百 MB，统一放在引擎 .cache/ 下，
# 该目录已在 .gitignore 中忽略，不会入库）
CODEBERT_CACHE_DIR = os.getenv(
    "CODEBERT_CACHE_DIR", str(BASE_DIR / ".cache" / "huggingface")
)

# HuggingFace 访问端点：官方站在本机网络环境连接超时，默认使用国内镜像
# hf-mirror.com；网络可直连官方站时可在 .env 中覆盖为 https://huggingface.co
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "https://hf-mirror.com")

# 必须在 huggingface_hub / transformers 被导入之前设置：
#   HF_ENDPOINT     模型下载端点（镜像/官方可切换）
#   HF_HOME         总缓存根（hub/datasets/modules 等均落在此处）
#   HF_HUB_CACHE    模型仓库快照目录（transformers 5.x 读取此项）
# 已显式配置过环境变量时尊重用户配置，不覆盖。
os.environ.setdefault("HF_ENDPOINT", HF_ENDPOINT)
os.environ.setdefault("HF_HOME", CODEBERT_CACHE_DIR)
os.environ.setdefault("HF_HUB_CACHE", str(Path(CODEBERT_CACHE_DIR) / "hub"))
# 离线环境可显式设置 HF_HUB_OFFLINE=1，这里不改变默认在线行为
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


class Settings:
    """引擎配置（基础阶段为只读单例配置）。"""

    # 服务信息
    APP_NAME: str = "Code Defect Engine"
    SERVICE_CODE: str = "code-defect-engine"
    API_PREFIX: str = "/api/engine"

    # 服务监听
    APP_HOST: str = os.getenv("APP_HOST", "0.0.0.0")
    APP_PORT: int = int(os.getenv("APP_PORT", "8000"))

    # 模型文件目录（XGBoost JSON / 语义模型 pkl 等训练产物）
    MODEL_DIR: str = os.getenv("MODEL_DIR", "./models")

    # Git 本地仓库统一存放目录（项目根目录下 repositories/）
    REPOSITORIES_DIR: str = os.getenv("REPOSITORIES_DIR", str(BASE_DIR / "repositories"))

    # 日志级别
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

    # ---------------------------------------------------------------
    # 安全 / 部署配置（全部来自环境变量，代码不写死任何密钥）
    # ---------------------------------------------------------------

    # 内部鉴权令牌：由 Spring Boot 通过请求头 X-Engine-Token 携带。
    # 为空 = 未启用内部鉴权；默认 fail-closed（未配置即拒绝），
    # 仅当显式设置 ENGINE_ALLOW_UNAUTHENTICATED=true 时才放行（本地开发/测试）。
    INTERNAL_TOKEN: str = os.getenv("ENGINE_INTERNAL_TOKEN", "").strip()

    # 显式开发开关：允许在未配置 ENGINE_INTERNAL_TOKEN 时放行内部接口。
    # 生产环境必须保持 false，否则未鉴权的 /internal/** 写操作可被任意客户端调用。
    ALLOW_UNAUTHENTICATED: bool = os.getenv(
        "ENGINE_ALLOW_UNAUTHENTICATED", "false"
    ).lower() in ("1", "true", "yes", "on")

    # 允许跨域的来源（逗号分隔）。默认只放行本地前端开发端口，
    # 不使用 "*" + allow_credentials 的危险组合；置空表示不允许浏览器跨域。
    ALLOWED_ORIGINS: List[str] = [
        origin.strip()
        for origin in os.getenv("ENGINE_ALLOWED_ORIGINS", "http://localhost:5173").split(",")
        if origin.strip()
    ]

    # 是否开放 /docs /redoc /openapi.json（生产 / 答辩模式可关闭）
    DOCS_ENABLED: bool = os.getenv("ENGINE_DOCS_ENABLED", "true").lower() in (
        "1", "true", "yes", "on",
    )

    # Git clone / fetch / pull 单次操作超时（秒），超时返回 GIT_TIMEOUT
    GIT_TIMEOUT: int = int(os.getenv("GIT_TIMEOUT", "300"))

    # 是否允许 file:// 与本地绝对路径作为仓库地址（仅供离线单元测试，
    # 生产环境必须保持 false，否则会绕过 https/http 协议白名单）。
    ALLOW_LOCAL_REPO_URLS: bool = os.getenv(
        "ENGINE_ALLOW_LOCAL_REPO_URLS", "false"
    ).lower() in ("1", "true", "yes", "on")

    # 仓库域名白名单（可选，逗号分隔，留空 = 不限制域名，仅限制协议为 http/https）。
    # 示例：github.com,gitee.com,gitlab.com
    ALLOWED_REPO_HOSTS: List[str] = [
        host.strip().lower()
        for host in os.getenv("ENGINE_ALLOWED_REPO_HOSTS", "").split(",")
        if host.strip()
    ]

    # ---------------------------------------------------------------
    # CodeBERT 语义特征阶段配置
    # ---------------------------------------------------------------

    # HuggingFace 下载端点（默认国内镜像，可在 .env 覆盖为官方站）
    HF_ENDPOINT: str = HF_ENDPOINT

    # 预训练代码模型（优先 microsoft/codebert-base，RoBERTa 架构，隐藏层 768 维）
    CODEBERT_MODEL: str = os.getenv("CODEBERT_MODEL", "microsoft/codebert-base")

    # HuggingFace 缓存根目录（首次启动自动下载，之后直接复用，不重复下载）
    CODEBERT_CACHE_DIR: str = CODEBERT_CACHE_DIR

    # 单样本最大 Token 长度（CodeBERT 上限 512；超长由 Tokenizer 截断，绝不崩溃）
    CODEBERT_MAX_LENGTH: int = int(os.getenv("CODEBERT_MAX_LENGTH", "512"))

    # 批量编码批大小（按显存/内存调整，避免一次性把全部数据放入 GPU 导致 OOM）
    CODEBERT_BATCH_SIZE: int = int(os.getenv("CODEBERT_BATCH_SIZE", "8"))

    # Commit 语义向量（Embedding）文件缓存目录
    EMBEDDINGS_DIR: str = os.getenv(
        "EMBEDDINGS_DIR", str(BASE_DIR / "data" / "embeddings")
    )

    # ---------------------------------------------------------------
    # LLM 风险解释阶段配置（统一 OpenAI 兼容协议，禁止硬编码 key）
    # ---------------------------------------------------------------

    # 提供商标识（仅记录/可扩展，当前实现走 OpenAI 兼容 /chat/completions）
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "deepseek")

    # 模型名（DeepSeek: deepseek-chat；DashScope: qwen-plus；Moonshot: moonshot-v1-8k）
    LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-chat")

    # OpenAI 兼容网关地址（不带 /chat/completions 后缀）
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")

    # API Key：只从环境变量 / .env 读取，代码与日志中绝不出现明文
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")

    # 单次请求超时（秒）
    LLM_TIMEOUT: float = float(os.getenv("LLM_TIMEOUT", "60"))

    # 生成上限 token / 温度（低温保证 JSON 稳定）
    LLM_MAX_TOKENS: int = int(os.getenv("LLM_MAX_TOKENS", "1200"))
    LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.2"))

    # 送入 LLM 的 Diff 总字符上限与单文件字符上限（超长必裁剪）
    LLM_MAX_DIFF_CHARS: int = int(os.getenv("LLM_MAX_DIFF_CHARS", "12000"))
    LLM_MAX_FILE_CHARS: int = int(os.getenv("LLM_MAX_FILE_CHARS", "4000"))

    # 送入 LLM 的 SHAP JIT 特征条数（768 维 embedding 绝不逐维发送）
    LLM_TOP_N: int = int(os.getenv("LLM_TOP_N", "10"))


settings = Settings()
