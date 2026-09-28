"""CodeBERT 缺陷预测模型：CodeBERT 主干 → CLS(768) → Dropout → Linear(2)。

- 主干与分词器全部从本地目录离线加载（local_files_only=True），
  缺失时抛出明确错误并提示手动下载，绝不尝试联网；
- 输出两类 logits（0=normal，1=defect）；
- extract_embedding() 返回 <[BOS_never_used_51bce0c785ca2f68081bfa7d91973934]> 的 768 维向量，供后续 XGBoost /
  LLM 融合阶段直接复用，本阶段不实现融合。
"""

from pathlib import Path
from typing import Optional

import torch
import torch.nn as nn
from transformers import AutoModel

from app.core.logger import get_logger
from app.finetune.finetune_config import CODEBERT_LOCAL_DIR

logger = get_logger(__name__)


class LocalModelError(RuntimeError):
    """本地 CodeBERT 权重 / 分词器缺失或无法离线加载。"""


_REQUIRED_BASE_FILES = ("config.json", "vocab.json", "merges.txt")
_WEIGHT_CANDIDATES = ("model.safetensors", "pytorch_model.bin")


def verify_local_model(model_dir: Optional[str] = None) -> Path:
    """校验本地模型目录与必需文件，返回目录路径；缺失时抛 LocalModelError。"""
    model_dir = Path(model_dir or CODEBERT_LOCAL_DIR)
    if not model_dir.exists():
        raise LocalModelError(
            f"本地 CodeBERT 模型目录不存在：{model_dir}\n"
            "请手动下载 microsoft/codebert-base 全部文件到该目录"
            "（config.json / pytorch_model.bin / vocab.json / merges.txt / "
            "tokenizer_config.json / special_tokens_map.json），本系统不会自动联网下载。"
        )
    missing = [name for name in _REQUIRED_BASE_FILES if not (model_dir / name).exists()]
    if missing:
        raise LocalModelError(
            f"模型目录缺少必需文件：{missing}（目录：{model_dir}）"
        )
    if not any((model_dir / w).exists() for w in _WEIGHT_CANDIDATES):
        raise LocalModelError(
            f"未找到模型权重（期望 model.safetensors 或 pytorch_model.bin，目录：{model_dir}）"
        )
    return model_dir


def load_codebert_base(model_dir: Optional[str] = None):
    """离线加载 CodeBERT 主干（RoBERTa 结构）。"""
    model_dir = verify_local_model(model_dir)
    try:
        base = AutoModel.from_pretrained(str(model_dir), local_files_only=True)
    except OSError as e:
        raise LocalModelError(
            f"离线加载 CodeBERT 失败：{e}（请确认权重完整且未开启联网依赖）"
        ) from e
    return base


class CodeBertForDefectPrediction(nn.Module):
    """CodeBERT + 二分类头（normal / defect）。"""

    def __init__(
        self,
        model_dir: Optional[str] = None,
        num_labels: int = 2,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.codebert = load_codebert_base(model_dir)
        self.hidden_size = int(self.codebert.config.hidden_size)
        self.num_labels = int(num_labels)
        self.dropout = nn.Dropout(dropout)
        self.classifier = nn.Linear(self.hidden_size, self.num_labels)
        self._dropout_p = float(dropout)

    def encode(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        """返回 <[BOS_never_used_51bce0c785ca2f68081bfa7d91973934]> 隐状态 (batch, hidden_size)，不经过 Dropout。"""
        outputs = self.codebert(input_ids=input_ids, attention_mask=attention_mask)
        return outputs.last_hidden_state[:, 0, :]

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor,
    ) -> torch.Tensor:
        cls = self.encode(input_ids, attention_mask)
        pooled = self.dropout(cls)
        return self.classifier(pooled)

    @torch.no_grad()
    def extract_embedding(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor,
    ) -> torch.Tensor:
        """对外暴露的 768 维语义向量接口（供后续融合阶段使用）。"""
        was_training = self.training
        self.eval()
        emb = self.encode(input_ids, attention_mask)
        if was_training:
            self.train()
        return emb
