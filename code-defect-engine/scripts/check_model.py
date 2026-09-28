"""离线 CodeBERT 模型自检脚本。

检查项：
    1) 本地模型目录与必需文件（config/vocab/merges/权重）；
    2) 以 local_files_only=True 离线加载 tokenizer 与主干（绝不联网）；
    3) CUDA 可用时再做 GPU forward / backward 冒烟；无 CUDA 则明确 SKIP
       （离线加载是本脚本在 CPU 环境也要验证的关键项）。

用法：
    python scripts/check_model.py
"""

import os
import sys
from pathlib import Path

# 允许直接 `python scripts/check_model.py` 导入 app 包
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    import torch
    from transformers import AutoModel, AutoTokenizer

    from app.finetune.finetune_config import CODEBERT_LOCAL_DIR
    from app.finetune.model import verify_local_model

    model_path = verify_local_model()

    print("=" * 60)
    print("Local CodeBERT File Check")
    print("=" * 60)
    print(f"Model Path            : {model_path}")
    for name in ("config.json", "vocab.json", "merges.txt",
                 "tokenizer_config.json", "special_tokens_map.json"):
        mark = "[OK]  " if (model_path / name).exists() else "[MISS]"
        print(f"{mark} {name}")
    for w in ("model.safetensors", "pytorch_model.bin"):
        if (model_path / w).exists():
            size_mb = (model_path / w).stat().st_size / 1024 / 1024
            print(f"[OK]   weight: {w} ({size_mb:.1f} MB)")

    print("\n" + "=" * 60)
    print("Offline Load Test (local_files_only=True)")
    print("=" * 60)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    tokenizer = AutoTokenizer.from_pretrained(str(model_path), local_files_only=True)
    print("Tokenizer Load        : SUCCESS")
    model = AutoModel.from_pretrained(str(model_path), local_files_only=True)
    print("Model Load            : SUCCESS")
    print(f"Model Type            : {model.config.model_type}")
    print(f"Hidden Size           : {model.config.hidden_size}")
    print(f"Max Position Embed    : {model.config.max_position_embeddings}")
    assert model.config.hidden_size == 768, "CodeBERT hidden_size 应为 768"

    print("\n" + "=" * 60)
    print("CUDA Forward / Backward Test")
    print("=" * 60)
    if not torch.cuda.is_available():
        print("[SKIP] CUDA not available (current torch is CPU-only).")
        print("       Offline model load verified; GPU test will run after")
        print("       installing the CUDA build of PyTorch. Re-run check_gpu.py.")
        print("\n[OK] Local offline CodeBERT is ready. GPU tests pending CUDA torch.")
        return

    device = torch.device("cuda")
    model.to(device).train()
    head = torch.nn.Linear(model.config.hidden_size, 2).to(device)
    opt = torch.optim.AdamW(
        list(model.parameters()) + list(head.parameters()), lr=2e-5
    )
    texts = ["fix null pointer in user service", "rename variable and format"]
    enc = tokenizer(texts, return_tensors="pt", max_length=128,
                    truncation=True, padding=True)
    enc = {k: v.to(device) for k, v in enc.items()}

    with torch.no_grad():
        out = model(**enc)
    cls = out.last_hidden_state[:, 0, :]
    print(f"Forward output shape  : {tuple(out.last_hidden_state.shape)}")
    assert cls.shape[-1] == 768

    opt.zero_grad()
    logits = head(cls)
    loss = torch.nn.functional.cross_entropy(
        logits, torch.tensor([1, 0], device=device)
    )
    loss.backward()
    opt.step()
    print(f"Backward loss         : {loss.item():.6f}")
    print("\n[OK] CUDA forward/backward passed. Environment ready for training.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001 - 自检脚本统一捕获并给出可读输出
        print("=" * 60)
        print("CHECK FAILED:", type(e).__name__)
        print(str(e))
        print("Please fix the problem above before training (no auto-download).")
        sys.exit(1)
