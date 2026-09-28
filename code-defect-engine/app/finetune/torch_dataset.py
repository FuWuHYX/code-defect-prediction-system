"""CodeBERT 微调数据集：文本 → 512 token 定长张量。

- 单条 tokenize：max_length=512, truncation=True, padding="max_length"；
- 截断依赖 tokenizer 对 [COMMIT][FILE][DIFF] 文本的硬截断，
  配合 text_builder 的"先改动行后上下文"字符预算，形成可解释截断；
- 全部加载严格离线（local_files_only=True），不触发任何网络请求。
"""

from typing import List, Optional

import torch
from torch.utils.data import Dataset
from transformers import AutoTokenizer

from app.core.logger import get_logger
from app.finetune.finetune_config import CODEBERT_LOCAL_DIR, MAX_LENGTH

logger = get_logger(__name__)


def load_tokenizer(model_dir: Optional[str] = None):
    """从本地目录离线加载 CodeBERT/RoBERTa 分词器。"""
    model_dir = str(model_dir or CODEBERT_LOCAL_DIR)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    logger.info("tokenizer loaded offline: %s", model_dir)
    return tokenizer


class CommitTorchDataset(Dataset):
    """微调样本数据集（每条返回 input_ids / attention_mask / label / commit_id）。"""

    def __init__(
        self,
        samples: List,
        tokenizer,
        max_length: int = MAX_LENGTH,
    ):
        self.samples = list(samples)
        self.tokenizer = tokenizer
        self.max_length = int(max_length)

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> dict:
        sample = self.samples[idx]
        encoded = self.tokenizer(
            sample.text,
            truncation=True,
            padding="max_length",
            max_length=self.max_length,
            return_tensors="pt",
        )
        # tokenizer 单条返回带 batch 维 (1, L)，squeeze 成 (L,)
        item = {
            "input_ids": encoded["input_ids"].squeeze(0).long(),
            "attention_mask": encoded["attention_mask"].squeeze(0).long(),
            "labels": torch.tensor(sample.label, dtype=torch.long),
            "commit_id": sample.commit_id,
        }
        return item


def make_loader(dataset, batch_size: int, shuffle: bool, pad_token_id: int = 1):
    """构造 DataLoader（已定长 padding，默认 collate 即可堆叠）。"""
    return torch.utils.data.DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=shuffle,
        num_workers=0,
        pin_memory=torch.cuda.is_available(),
    )
