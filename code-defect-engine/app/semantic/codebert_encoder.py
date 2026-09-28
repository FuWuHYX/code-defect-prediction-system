"""CodeBERT 编码器（延迟加载单例）。

职责：
    - 通过 Hugging Face Transformers 加载 microsoft/codebert-base；
    - 模型下载到 settings.CODEBERT_CACHE_DIR（HF_HOME 已在 config 中提前注入），
      首次启动下载、之后直接复用缓存，不重复下载；
    - device 自动选择：可用 GPU 时使用 CUDA，否则回退 CPU，启动加载日志明确输出；
    - 输出固定维度语义向量：取 <[BOS_never_used_51bce0c785ca2f68081bfa7d91973934]> 位置隐状态（CLS 策略，全项目固定，不与
      mean pooling 混用），codebert-base 为 768 维；
    - 分批编码（batch_size 可配），避免一次性把全部数据放入 GPU 导致 OOM；
    - Tokenizer truncation=True + max_length 硬截断，超长 Diff 不会崩溃。

torch / transformers 采用函数内延迟导入：
    1) 保证 config.py 的 HF_HOME 环境变量先生效；
    2) 不使用语义能力的其它接口无需承担深度学习库加载开销。
"""

import threading
from typing import List, Optional

import numpy as np

from app.core.config import settings
from app.core.logger import get_logger

logger = get_logger(__name__)


class CodeBertLoadError(RuntimeError):
    """CodeBERT 模型/分词器加载失败（网络、缓存、依赖缺失等）。"""


class CodeBertEncoder:
    """CodeBERT 编码器单例（线程安全的延迟加载）。"""

    def __init__(self, model_name: str, cache_dir: str, max_length: int):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.max_length = max_length
        self._tokenizer = None
        self._model = None
        self._torch = None
        self._device = None
        self._hidden_size: Optional[int] = None
        self._lock = threading.Lock()

    # ---------------------------------------------------------------
    # 加载 / device
    # ---------------------------------------------------------------

    def _ensure_loaded(self) -> None:
        if self._model is not None and self._tokenizer is not None:
            return
        with self._lock:
            if self._model is not None and self._tokenizer is not None:
                return
            self._load()

    def _load(self) -> None:
        logger.info(
            "loading CodeBERT model: model=%s cache_dir=%s max_length=%s",
            self.model_name, self.cache_dir, self.max_length,
        )
        try:
            import torch  # 延迟导入
            from transformers import AutoModel, AutoTokenizer
        except ImportError as e:  # pragma: no cover - 环境缺失类错误
            raise CodeBertLoadError(
                f"深度学习依赖缺失，无法加载 CodeBERT：{e}（请在引擎虚拟环境安装 torch / transformers）"
            ) from e

        self._torch = torch
        # device：GPU 可用则 CUDA，否则 CPU（torch 为 CPU 版本时自动走 CPU）
        if torch.cuda.is_available():
            self._device = torch.device("cuda")
        else:
            self._device = torch.device("cpu")

        try:
            self._tokenizer = AutoTokenizer.from_pretrained(
                self.model_name, cache_dir=self.cache_dir
            )
            self._model = AutoModel.from_pretrained(
                self.model_name, cache_dir=self.cache_dir
            )
        except OSError as e:
            raise CodeBertLoadError(
                f"CodeBERT 模型下载/加载失败（model={self.model_name}）：{e}。"
                "请检查网络或代理配置，模型将缓存到引擎 .cache 目录，无需重复下载。"
            ) from e
        except Exception as e:  # noqa: BLE001 - 转换为面向调用方的统一异常
            raise CodeBertLoadError(f"CodeBERT 模型加载失败：{e}") from e

        self._model.to(self._device)
        self._model.eval()
        self._hidden_size = int(getattr(self._model.config, "hidden_size", 768))

        gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU-only build"
        logger.info(
            "CodeBERT ready: device=%s (%s) hidden_size=%d pooling=CLS "
            "params=%s cache_dir=%s",
            self._device, gpu_name, self._hidden_size,
            sum(p.numel() for p in self._model.parameters()), self.cache_dir,
        )

    @property
    def device(self) -> str:
        self._ensure_loaded()
        return str(self._device)

    @property
    def hidden_size(self) -> int:
        self._ensure_loaded()
        assert self._hidden_size is not None
        return self._hidden_size

    def is_ready(self) -> bool:
        return self._model is not None and self._tokenizer is not None

    # ---------------------------------------------------------------
    # 编码
    # ---------------------------------------------------------------

    def encode(self, texts: List[str], batch_size: Optional[int] = None) -> np.ndarray:
        """批量文本 → CLS Embedding 矩阵。

        returns: np.ndarray, shape=(len(texts), hidden_size), dtype=float32
        """
        if not texts:
            return np.zeros((0, 768), dtype=np.float32)

        self._ensure_loaded()
        torch = self._torch
        bs = int(batch_size or settings.CODEBERT_BATCH_SIZE)
        bs = max(1, bs)

        vectors: List[np.ndarray] = []
        for start in range(0, len(texts), bs):
            batch = list(texts[start:start + bs])
            # padding 对齐批内最长；truncation + max_length 硬截断，超长不崩溃
            encoded = self._tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="pt",
            )
            encoded = {k: v.to(self._device) for k, v in encoded.items()}
            with torch.inference_mode():
                outputs = self._model(**encoded)
                # 固定策略：CLS token（位置 0）的隐状态作为整段变更的语义向量
                cls = outputs.last_hidden_state[:, 0, :]
            vectors.append(cls.detach().cpu().to(torch.float32).numpy())

            if (start // bs) % 10 == 0:
                logger.info(
                    "codebert encode progress: %d/%d batches=%d device=%s",
                    min(start + bs, len(texts)), len(texts),
                    (start // bs) + 1, self._device,
                )

        result = np.concatenate(vectors, axis=0).astype(np.float32, copy=False)
        logger.info("codebert encode finished: texts=%d dim=%d", result.shape[0], result.shape[1])
        return result


# 进程级单例（模型加载耗时且占内存，全程复用）
_encoder: Optional[CodeBertEncoder] = None


def get_encoder() -> CodeBertEncoder:
    """获取 CodeBERT 编码器单例（首次调用触发下载/加载）。"""
    global _encoder
    if _encoder is None:
        _encoder = CodeBertEncoder(
            model_name=settings.CODEBERT_MODEL,
            cache_dir=settings.CODEBERT_CACHE_DIR,
            max_length=settings.CODEBERT_MAX_LENGTH,
        )
    return _encoder
