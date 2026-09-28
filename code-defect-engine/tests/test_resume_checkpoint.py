"""CodeBERT 断点续训测试（CPU，极小模型，不依赖 GPU / DB / 真实 CodeBERT）。

覆盖（规格二十七 resume + CodeBERT 组）：
    - checkpoint 保存内容完整性（optimizer/scheduler/scaler/RNG/进度）
    - resume 后 epoch / global_step / optimizer / scheduler / scaler 恢复
    - KeyboardInterrupt → checkpoint_interrupt.pt + epoch 内 step 精度
    - --continue-finetune 只载权重（目录 model.pt 布局 / 训练 .pt 布局）
    - CUDA required（force_gpu=True 且无 GPU 时停止）
"""

from pathlib import Path

import pytest
import torch
from torch import nn

from app.finetune.data_source import CommitSample
from app.finetune.finetune_config import TrainArgs
from app.finetune.resume import (
    RESUME_INTERRUPT_NAME,
    RESUME_LAST_NAME,
    ResumeStateError,
    continue_finetune_load,
    load_resume_checkpoint,
    peek_checkpoint_info,
    save_resume_checkpoint,
)
from app.finetune.torch_dataset import CommitTorchDataset, make_loader
from app.finetune.trainer import GpuUnavailableError, train_model

torch.manual_seed(42)


# ---------------------------------------------------------------
# 极小可训练模型（替代 CodeBERT，接口兼容 train_model）
# ---------------------------------------------------------------

class TinyClassifier(nn.Module):
    """接受 (input_ids, attention_mask) 的小 MLP；词表大小 512。

    提供 save_checkpoint 所需的元属性（hidden_size/num_labels/_dropout_p），
    使 train_model 每轮的推理布局 checkpoint 真实生成。
    """

    def __init__(self, vocab=512, dim=16):
        super().__init__()
        self.emb = nn.Embedding(vocab, dim)
        self.head = nn.Linear(dim, 2)
        self.hidden_size = dim
        self.num_labels = 2
        self._dropout_p = 0.0

    def forward(self, input_ids, attention_mask):
        x = self.emb(input_ids).mean(dim=1)
        return self.head(x)


class SaveOnlyTokenizer:
    """仅满足 save_checkpoint 的 tokenizer.save_pretrained 调用。"""

    def save_pretrained(self, path):
        Path(path).mkdir(parents=True, exist_ok=True)


def _sample(i, label):
    return CommitSample(
        commit_id=i, commit_hash=f"h{i}", project_id=1,
        text=f"commit number {i} changes", label=label,
        commit_time=None, label_source=None, diff_source="git",
        used_files=1, skipped_binary=0, skipped_path=0,
        truncated=False, text_chars=20,
    )


def _loaders(n=8, batch_size=2):
    samples = [_sample(i, 1 if i % 2 == 0 else 0) for i in range(n)]

    class HashTokenizer:
        max_length = 16

        def __call__(self, texts, **kw):
            # 数据集逐条传入单个字符串（与真实 tokenizer 单条调用一致）
            if isinstance(texts, str):
                texts = [texts]
            ids, atts = [], []
            for t in texts:
                seq = [hash(c) % 500 + 1 for c in t[:14]]
                seq = seq + [0] * (14 - len(seq))
                ids.append(seq)
                atts.append([1] * len(seq))
            return {
                "input_ids": torch.tensor(ids),
                "attention_mask": torch.tensor(atts),
            }

    tok = HashTokenizer()
    train_loader = make_loader(
        CommitTorchDataset(samples, tok, 16), batch_size=batch_size, shuffle=False
    )
    val_loader = make_loader(
        CommitTorchDataset(samples, tok, 16), batch_size=batch_size, shuffle=False
    )
    return train_loader, val_loader, samples


def _make_state(model):
    """构造与 train_model 相同形状的 optimizer/scheduler/scaler。"""
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda s: 1.0)
    scaler = torch.amp.GradScaler("cpu", enabled=False)
    return optimizer, scheduler, scaler


# ---------------------------------------------------------------
# save/load 全状态一致性
# ---------------------------------------------------------------

def test_checkpoint_roundtrip_restores_all_states(tmp_path):
    model_a = TinyClassifier()
    optimizer, scheduler, scaler = _make_state(model_a)
    # 制造非初始状态
    X = torch.randint(0, 500, (4, 8))
    loss = nn.functional.cross_entropy(
        model_a(X, torch.ones_like(X)), torch.tensor([1, 0, 1, 0])
    )
    loss.backward()
    optimizer.step()
    scheduler.step()
    path = tmp_path / "checkpoint_last.pt"

    save_resume_checkpoint(
        path, model=model_a, optimizer=optimizer, scheduler=scheduler,
        scaler=scaler, current_epoch=2, steps_in_epoch=3, global_step=7,
        best_val_f1=0.83, patience_counter=1, config={"epochs": 3},
        history=[{"epoch": 1, "val_f1": 0.8}],
        dataset_version="dataset_v002", split_version="TIME_BASED(seed=42)",
    )
    assert path.exists()

    # 全新模型/优化器恢复
    model_b = TinyClassifier()
    optimizer_b, scheduler_b, scaler_b = _make_state(model_b)
    info = load_resume_checkpoint(
        path, model=model_b, optimizer=optimizer_b,
        scheduler=scheduler_b, scaler=scaler_b,
    )

    # 进度字段
    assert info["current_epoch"] == 2
    assert info["steps_in_epoch"] == 3
    assert info["global_step"] == 7
    assert info["best_val_f1"] == pytest.approx(0.83)
    assert info["dataset_version"] == "dataset_v002"
    assert info["split_version"] == "TIME_BASED(seed=42)"
    assert info["history"] and info["history"][0]["epoch"] == 1

    # 模型权重恢复
    for (k1, v1), (k2, v2) in zip(model_a.state_dict().items(),
                                  model_b.state_dict().items()):
        assert k1 == k2 and torch.equal(v1, v2)

    # optimizer 恢复（step 计数与动量 buffer 非初始）
    steps_a = [s["step"] for s in optimizer.state_dict()["state"].values()]
    steps_b = [s["step"] for s in optimizer_b.state_dict()["state"].values()]
    assert steps_a and steps_b == steps_a, "optimizer state 必须被恢复"

    # scheduler 恢复
    assert scheduler_b.last_epoch == scheduler.last_epoch

    # scaler 恢复
    assert scaler_b.state_dict() == scaler.state_dict()

    # RNG 状态恢复（保存后再扰动，恢复后应回到保存时刻）
    before = torch.rand(3)
    torch.manual_seed(999)
    load_resume_checkpoint(path, model=model_b)  # 再次恢复（含 RNG）
    after = torch.rand(3)
    assert torch.equal(before, after), "torch RNG 状态未恢复"


def test_peek_and_missing_checkpoint(tmp_path):
    with pytest.raises(ResumeStateError):
        peek_checkpoint_info(tmp_path / "nope.pt")
    with pytest.raises(ResumeStateError):
        load_resume_checkpoint(tmp_path / "nope.pt", model=TinyClassifier())

    model = TinyClassifier()
    optimizer, scheduler, scaler = _make_state(model)
    path = tmp_path / "c.pt"
    save_resume_checkpoint(path, model=model, optimizer=optimizer,
                           scheduler=scheduler, scaler=scaler,
                           current_epoch=1, steps_in_epoch=0, global_step=4,
                           best_val_f1=0.5, patience_counter=0,
                           config={}, history=[])
    info = peek_checkpoint_info(path)
    assert info["current_epoch"] == 1 and info["global_step"] == 4


# ---------------------------------------------------------------
# train_model 级：epoch 末 checkpoint + global_step
# ---------------------------------------------------------------

def test_train_model_saves_resume_checkpoint_each_epoch(tmp_path):
    train_loader, val_loader, samples = _loaders(n=8, batch_size=2)
    model = TinyClassifier()
    args = TrainArgs(epochs=1, batch_size=2, use_amp=False,
                     early_stopping=False)
    run_dir = tmp_path / "run1"

    train_model(
        model=model, tokenizer=SaveOnlyTokenizer(),
        train_loader=train_loader, val_loader=val_loader,
        train_samples=samples, args=args,
        best_dir=tmp_path / "best", last_dir=tmp_path / "last",
        force_gpu=False, run_dir=run_dir,
        save_every_epoch=1, dataset_version="dataset_v002",
        split_version="STRATIFIED_RANDOM(seed=42)",
    )
    last = run_dir / RESUME_LAST_NAME
    assert last.exists()
    info = peek_checkpoint_info(last)
    # 8 样本 / batch 2 = 4 步；epoch 末保存 → epoch 完成、批内步数归零
    assert info["current_epoch"] == 1
    assert info["steps_in_epoch"] == 0
    assert info["global_step"] == 4
    assert info["dataset_version"] == "dataset_v002"
    # 训练级 checkpoint 与推理布局并存
    assert (tmp_path / "best" / "model.pt").exists()
    assert (tmp_path / "last" / "model.pt").exists()


def test_train_model_resume_continues_global_step(tmp_path):
    train_loader, val_loader, samples = _loaders(n=8, batch_size=2)
    run_dir = tmp_path / "run2"
    args = TrainArgs(epochs=2, batch_size=2, use_amp=False,
                     early_stopping=False)

    # 第一轮：只训 1 epoch
    m1 = TinyClassifier()
    train_model(
        model=m1, tokenizer=SaveOnlyTokenizer(),
        train_loader=train_loader, val_loader=val_loader,
        train_samples=samples, args=TrainArgs(epochs=1, batch_size=2,
                                              use_amp=False),
        best_dir=run_dir / "best", last_dir=run_dir / "last",
        force_gpu=False, run_dir=run_dir, save_every_epoch=1,
        dataset_version="dataset_v002",
    )
    state_after_e1 = peek_checkpoint_info(run_dir / RESUME_LAST_NAME)
    assert state_after_e1["global_step"] == 4

    # 第二轮：从 checkpoint resume（恢复 optimizer/scheduler/scaler 后继续）
    m2 = TinyClassifier()
    history = train_model(
        model=m2, tokenizer=SaveOnlyTokenizer(),
        train_loader=train_loader, val_loader=val_loader,
        train_samples=samples, args=args,
        best_dir=run_dir / "best2", last_dir=run_dir / "last2",
        force_gpu=False, run_dir=run_dir,
        resume_path=run_dir / RESUME_LAST_NAME,
        save_every_epoch=1, dataset_version="dataset_v002",
    )
    # 从 epoch=2 开始（epoch1 已完成），最终 global_step = 8
    final = peek_checkpoint_info(run_dir / RESUME_LAST_NAME)
    assert final["global_step"] == 8
    assert final["current_epoch"] == 2
    # history 从 checkpoint 恢复（含 epoch1）+ 新增 epoch2 → epoch1 未被重跑
    assert [r.epoch for r in history] == [1, 2]
    # epoch2 完成了真实参数更新：m2（resume 后多训一轮）与 m1（仅 1 轮）权重不同
    # （相同 seed 初始化 + checkpoint 恢复起点一致；训练可能在 CUDA，统一移 CPU）
    w1 = {k: v.detach().cpu() for k, v in m1.state_dict().items()}
    w2 = {k: v.detach().cpu() for k, v in m2.state_dict().items()}
    assert any(not torch.equal(w1[k], w2[k]) for k in w1), \
        "resume 续训后权重未更新"


# ---------------------------------------------------------------
# train_model 级：KeyboardInterrupt → checkpoint_interrupt.pt
# ---------------------------------------------------------------

class InterruptAfterBatches(TinyClassifier):
    """第 N 次 forward 抛 KeyboardInterrupt，模拟训练中 Ctrl+C。"""

    def __init__(self, raise_on_call):
        super().__init__()
        self.calls = 0
        self.raise_on_call = raise_on_call

    def forward(self, input_ids, attention_mask):
        self.calls += 1
        if self.calls >= self.raise_on_call:
            raise KeyboardInterrupt
        return super().forward(input_ids, attention_mask)


def test_keyboard_interrupt_saves_interrupt_checkpoint(tmp_path):
    train_loader, val_loader, samples = _loaders(n=8, batch_size=2)
    run_dir = tmp_path / "run3"
    model = InterruptAfterBatches(raise_on_call=2)  # 第 2 个 batch 中断

    with pytest.raises(KeyboardInterrupt):
        train_model(
            model=model, tokenizer=SaveOnlyTokenizer(),
            train_loader=train_loader, val_loader=val_loader,
            train_samples=samples, args=TrainArgs(epochs=1, batch_size=2,
                                                  use_amp=False),
            best_dir=tmp_path / "b", last_dir=tmp_path / "l",
            force_gpu=False, run_dir=run_dir,
        )
    interrupt = run_dir / RESUME_INTERRUPT_NAME
    assert interrupt.exists()
    info = peek_checkpoint_info(interrupt)
    # 第 1 个 batch 正常（step=1），第 2 个 batch forward 时中断（step=2）
    assert info["current_epoch"] == 1
    assert info["steps_in_epoch"] == 2
    assert info["global_step"] == 1  # 只有第 1 步完成优化更新
    # 中断点可被 resume 机制读取
    assert load_resume_checkpoint(interrupt, model=TinyClassifier())[
        "steps_in_epoch"
    ] == 2


# ---------------------------------------------------------------
# continue-finetune：只载权重，不动 source
# ---------------------------------------------------------------

def test_continue_finetune_from_model_pt_dir(tmp_path):
    src = TinyClassifier()
    src_dir = tmp_path / "codebert_v1"
    src_dir.mkdir()
    # save_checkpoint 推理布局（model.pt）直接由 torch.save 生成同构文件
    torch.save(src.state_dict(), src_dir / "model.pt")

    dst = TinyClassifier()
    with torch.no_grad():
        dst.head.weight.fill_(9.9)
    info = continue_finetune_load(dst, src_dir, device="cpu")
    assert info["source_layout"] == "model.pt"
    for (k1, v1), (k2, v2) in zip(src.state_dict().items(),
                                  dst.state_dict().items()):
        assert k1 == k2 and torch.equal(v1, v2), "权重必须完全一致"

    # source 未被修改（再次加载结果一致）
    dst2 = TinyClassifier()
    continue_finetune_load(dst2, src_dir, device="cpu")
    for (_, v1), (_, v2) in zip(dst.state_dict().items(),
                                dst2.state_dict().items()):
        assert torch.equal(v1, v2)


def test_continue_finetune_from_resume_pt(tmp_path):
    src = TinyClassifier()
    optimizer, scheduler, scaler = _make_state(src)
    path = tmp_path / "checkpoint_best.pt"
    save_resume_checkpoint(path, model=src, optimizer=optimizer,
                           scheduler=scheduler, scaler=scaler,
                           current_epoch=3, steps_in_epoch=0, global_step=12,
                           best_val_f1=0.7, patience_counter=0,
                           config={}, history=[])
    dst = TinyClassifier()
    info = continue_finetune_load(dst, path, device="cpu")
    assert info["source_layout"] == "resume_checkpoint"
    assert info["base_epoch"] == 3
    for (_, v1), (_, v2) in zip(src.state_dict().items(),
                                dst.state_dict().items()):
        assert torch.equal(v1, v2)


def test_continue_finetune_invalid_source(tmp_path):
    with pytest.raises(ResumeStateError):
        continue_finetune_load(TinyClassifier(), tmp_path / "none.bin")
    bad = tmp_path / "bad.pt"
    torch.save({"unrelated": 1}, bad)
    with pytest.raises(ResumeStateError):
        continue_finetune_load(TinyClassifier(), bad)


# ---------------------------------------------------------------
# CUDA required
# ---------------------------------------------------------------

@pytest.mark.skipif(torch.cuda.is_available(), reason="无 GPU 环境才可验证")
def test_gpu_required_stops_training(tmp_path):
    train_loader, val_loader, samples = _loaders(n=4, batch_size=2)
    with pytest.raises(GpuUnavailableError):
        train_model(
            model=TinyClassifier(), tokenizer=SaveOnlyTokenizer(),
            train_loader=train_loader, val_loader=val_loader,
            train_samples=samples, args=TrainArgs(epochs=1, use_amp=False),
            best_dir=tmp_path / "b", last_dir=tmp_path / "l",
            force_gpu=True,
        )
