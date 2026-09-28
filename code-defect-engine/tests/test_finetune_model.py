"""模型 / 数据集 / checkpoint / 训练器组件的 CPU 单元测试。

使用随机初始化的极小 RoBERTa（hidden=32, 1 层）写入临时目录，
模拟本地离线 CodeBERT，不依赖 475MB 真实权重，也不访问网络。
"""

from pathlib import Path

import pytest
import torch

from app.finetune.data_source import CommitSample
from app.finetune.finetune_config import (
    MODEL_HEAD_CONFIG_FILE,
    MODEL_WEIGHTS_FILE,
    TRAINING_CONFIG_FILE,
    TrainArgs,
)
from app.finetune.checkpoint import save_checkpoint
from app.finetune.model import CodeBertForDefectPrediction, verify_local_model
from app.finetune.torch_dataset import CommitTorchDataset
from app.finetune.trainer import (
    GpuUnavailableError,
    compute_class_weights,
    require_gpu,
)


# ---------------------------------------------------------------
# 极小离线 RoBERTa 夹具
# ---------------------------------------------------------------

@pytest.fixture(scope="module")
def tiny_model_dir(tmp_path_factory):
    from transformers import RobertaConfig, RobertaModel

    d = tmp_path_factory.mktemp("tiny_codebert")
    cfg = RobertaConfig(
        vocab_size=100,
        hidden_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        intermediate_size=64,
        max_position_embeddings=128,
        pad_token_id=0,
    )
    RobertaModel(cfg).save_pretrained(str(d))
    # 占位分词器文件（verify_local_model 校验存在性；本夹具只测主干结构）
    (d / "vocab.json").write_text('{"<s>": 0}', encoding="utf-8")
    (d / "merges.txt").write_text("#version: 0.2\n", encoding="utf-8")
    return d


class FakeTokenizer:
    def __init__(self, max_length=32):
        self.max_length = max_length

    def __call__(self, text, truncation=True, padding="max_length",
                 max_length=None, return_tensors=None):
        length = max_length or self.max_length
        ids = [1]
        for ch in text:
            if len(ids) >= length - 1:
                break
            ids.append(ord(ch) % 90 + 5)
        att = [1] * len(ids)
        if len(ids) < length:
            pad = length - len(ids)
            ids += [0] * pad
            att += [0] * pad
        return {
            "input_ids": torch.tensor([ids]),
            "attention_mask": torch.tensor([att]),
        }

    def save_pretrained(self, path):
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        (path / "tokenizer.placeholder").write_text("fake", encoding="utf-8")


def _sample(i, label, text=None):
    return CommitSample(
        commit_id=i, commit_hash=f"h{i}", project_id=1,
        text=text or f"commit number {i} " * 3,
        label=label, commit_time=None, label_source=None, diff_source="git",
        used_files=1, skipped_binary=0, skipped_path=0,
        truncated=False, text_chars=20,
    )


# ---------------------------------------------------------------
# 本地模型校验
# ---------------------------------------------------------------

def test_verify_local_model_ok(tiny_model_dir):
    assert verify_local_model(str(tiny_model_dir)) == tiny_model_dir


def test_verify_local_model_missing(tmp_path):
    from app.finetune.model import LocalModelError

    with pytest.raises(LocalModelError):
        verify_local_model(str(tmp_path / "does_not_exist"))


# ---------------------------------------------------------------
# 模型前向 / 反向 / embedding
# ---------------------------------------------------------------

def test_model_forward_and_embedding(tiny_model_dir):
    model = CodeBertForDefectPrediction(
        model_dir=str(tiny_model_dir), num_labels=2, dropout=0.1
    )
    tokenizer = FakeTokenizer()
    enc = tokenizer(["a", "b"], max_length=16)
    # FakeTokenizer 单条形状，手动堆成 batch=2
    input_ids = torch.cat([enc["input_ids"], enc["input_ids"]], dim=0)
    att = torch.cat([enc["attention_mask"], enc["attention_mask"]], dim=0)

    logits = model(input_ids, att)
    assert logits.shape == (2, 2)

    emb = model.extract_embedding(input_ids, att)
    assert emb.shape == (2, 32)
    assert emb.dtype == torch.float32


def test_backward_propagates_into_codebert(tiny_model_dir):
    model = CodeBertForDefectPrediction(model_dir=str(tiny_model_dir))
    tokenizer = FakeTokenizer()
    enc = tokenizer("hello", max_length=16)
    logits = model(enc["input_ids"], enc["attention_mask"])
    loss = torch.nn.functional.cross_entropy(logits, torch.tensor([1]))
    loss.backward()
    grads = [
        p.grad is not None and float(p.grad.abs().sum()) > 0
        for p in model.codebert.parameters()
    ]
    assert any(grads), "梯度应回传到 CodeBERT 主干（全量微调）"


# ---------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------

def test_dataset_shapes_and_padding():
    samples = [_sample(1, 0), _sample(2, 1)]
    ds = CommitTorchDataset(samples, FakeTokenizer(max_length=24), max_length=24)
    assert len(ds) == 2
    item = ds[0]
    assert item["input_ids"].shape == (24,)
    assert item["attention_mask"].shape == (24,)
    assert item["labels"].dtype == torch.long
    assert int(item["labels"]) == 0
    assert item["commit_id"] == 1


# ---------------------------------------------------------------
# checkpoint 保存 / 权重往返
# ---------------------------------------------------------------

def test_checkpoint_save_and_reload(tiny_model_dir, tmp_path):
    model = CodeBertForDefectPrediction(model_dir=str(tiny_model_dir), dropout=0.1)
    tokenizer = FakeTokenizer()
    args = TrainArgs()
    ckpt = save_checkpoint(
        tmp_path / "best", model, tokenizer,
        training_config=args.as_dict(),
        metrics={"f1": 0.42, "epoch": 1},
        base_model_dir=str(tiny_model_dir),
    )
    assert (ckpt / MODEL_WEIGHTS_FILE).exists()
    assert (ckpt / MODEL_HEAD_CONFIG_FILE).exists()
    assert (ckpt / TRAINING_CONFIG_FILE).exists()
    assert (ckpt / "tokenizer" / "tokenizer.placeholder").exists()

    import json

    with open(ckpt / MODEL_HEAD_CONFIG_FILE, encoding="utf-8") as fh:
        head = json.load(fh)
    assert head["hidden_size"] == 32 and head["num_labels"] == 2
    assert head["max_length"] == 512

    # 权重往返：state_dict 可被同构模型加载且数值一致
    model2 = CodeBertForDefectPrediction(model_dir=str(tiny_model_dir))
    state = torch.load(ckpt / MODEL_WEIGHTS_FILE, map_location="cpu", weights_only=True)
    model2.load_state_dict(state)
    for (n1, p1), (n2, p2) in zip(model.named_parameters(), model2.named_parameters()):
        assert n1 == n2
        assert torch.allclose(p1, p2)


# ---------------------------------------------------------------
# 训练器纯组件
# ---------------------------------------------------------------

def test_compute_class_weights():
    samples = [_sample(i, 0) for i in range(20)] + [_sample(i, 1) for i in range(20, 30)]
    w = compute_class_weights(samples, torch.device("cpu"))
    # N=30: w_neg=30/(2*20)=0.75, w_pos=30/(2*10)=1.5
    assert float(w[0]) == pytest.approx(0.75)
    assert float(w[1]) == pytest.approx(1.5)


def test_compute_class_weights_rejects_single_class():
    samples = [_sample(i, 0) for i in range(5)]
    with pytest.raises(ValueError):
        compute_class_weights(samples, torch.device("cpu"))


def test_require_gpu_matches_environment():
    # 当前若为 CPU-only torch（本开发机正是），必须明确拒绝正式训练
    if not torch.cuda.is_available():
        with pytest.raises(GpuUnavailableError):
            require_gpu()
