"""缺陷预测推理器：加载 best checkpoint，对单 commit 输出概率与风险等级。

推理允许在无 GPU 时使用 CPU（与"正式训练必须 GPU"的红线不冲突）；
embedding 接口返回 768 维向量，供后续融合阶段使用。
"""

from dataclasses import dataclass
from typing import Optional

import numpy as np
import torch

from app.core.logger import get_logger
from app.finetune.checkpoint import load_checkpoint
from app.finetune.data_source import build_single_commit_text, connect_db
from app.finetune.finetune_config import BEST_CKPT_DIR, MAX_LENGTH
from app.finetune.metrics import risk_level

logger = get_logger(__name__)


@dataclass
class CommitPrediction:
    commit_id: int
    predicted_label: int          # 0=normal 1=defect
    defect_probability: float
    normal_probability: float
    risk: str                     # LOW / MEDIUM / HIGH
    diff_source: str
    text_chars: int
    truncated: bool


class DefectPredictor:
    def __init__(self, checkpoint_dir=BEST_CKPT_DIR, device: Optional[str] = None):
        if device is None:
            device = "cuda" if torch.cuda.is_available() else "cpu"
        self.device = torch.device(device)
        self.model, self.tokenizer, self.head_config = load_checkpoint(
            checkpoint_dir, device=device
        )
        self.max_length = int(self.head_config.get("max_length", MAX_LENGTH))
        if self.device.type == "cpu":
            logger.warning(
                "running inference on CPU (CUDA unavailable); "
                "result is valid but slower."
            )

    def _encode(self, text: str):
        encoded = self.tokenizer(
            text,
            truncation=True,
            padding="max_length",
            max_length=self.max_length,
            return_tensors="pt",
        )
        return {
            "input_ids": encoded["input_ids"].to(self.device),
            "attention_mask": encoded["attention_mask"].to(self.device),
        }

    @torch.no_grad()
    def predict_text(self, text: str) -> CommitPrediction:
        inputs = self._encode(text)
        logits = self.model(inputs["input_ids"], inputs["attention_mask"])
        probs = torch.softmax(logits.float(), dim=-1)[0]
        p_defect = float(probs[1])
        p_normal = float(probs[0])
        return CommitPrediction(
            commit_id=-1,
            predicted_label=int(logits.argmax(dim=-1)[0]),
            defect_probability=p_defect,
            normal_probability=p_normal,
            risk=risk_level(p_defect),
            diff_source="",
            text_chars=len(text),
            truncated=False,
        )

    def predict_sample(self, sample) -> CommitPrediction:
        pred = self.predict_text(sample.text)
        pred.commit_id = sample.commit_id
        pred.diff_source = sample.diff_source
        pred.text_chars = sample.text_chars
        pred.truncated = sample.truncated
        return pred

    def predict_commit_id(self, commit_id: int) -> CommitPrediction:
        conn = connect_db()
        try:
            sample, _ = build_single_commit_text(conn, commit_id)
        finally:
            conn.close()
        return self.predict_sample(sample)

    @torch.no_grad()
    def embedding(self, text: str) -> np.ndarray:
        """返回 768 维 CLS 向量（供后续融合阶段）。"""
        inputs = self._encode(text)
        vec = self.model.extract_embedding(
            inputs["input_ids"], inputs["attention_mask"]
        )
        return vec.detach().cpu().to(torch.float32).numpy()[0]
