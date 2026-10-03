# -*- coding: utf-8 -*-
"""将 MOJ_SDP 公开数据集（HonglingXia/MOJ_SDP，Apache Commons 20 项目）
转换为本系统外部数据集导入 JSON（scripts/import_external_dataset.py 的输入格式）。

数据来源：
    https://github.com/HonglingXia/MOJ_SDP
    论文：Multi-objective Just-in-time Software Defect Prediction by Fusing
          Expert Metrics and Semantic Metrics
    每个 CSV 为 commit 级样本，列结构：
        la,ld,nf,ns,nd,entropy,ndev,lt,nuc,age,exp,rexp,sexp,
        is_buggy_commit,<768 个无名语义向量列>
    即 13 维 JIT 专家指标 + 768 维预计算语义嵌入 + 0/1 标签。

映射策略（与本系统 15 维 JIT 对齐，见 app/schemas/model_schema.py FEATURE_NAMES）：
    13 个命名特征一一对应；本系统多出的 complexity / method_count 在该数据集中
    不存在，补 0.0（使用对应特征的模型需自行评估零填充影响）。
    768 维语义向量原样保留在 features["codebert_cls"]（注意：它由 MOJ_SDP 作者的
    编码器产生，并非本系统 codebert-base CLS，跨数据集拼接前须重新统一编码或仅做
    独立基线实验，切勿与 data/fusion/fusion_dataset.npz 的 768 维直接混训）。

用法：
    python scripts/convert_moj_sdp_dataset.py
    python scripts/convert_moj_sdp_dataset.py --csv-dir data/external/moj-sdp
    python scripts/convert_moj_sdp_dataset.py --max-projects 3   # 只转前 N 个项目

产物（按官方 train/test 划分分两个文件，避免单 JSON 过大）：
    data/external/moj-sdp/moj_sdp_train.json
    data/external/moj-sdp/moj_sdp_test.json
    data/external/moj-sdp/moj_sdp_convert_report.json

随后导入（先 dry-run，再 --apply 写 external_dataset_sample）：
    python scripts/import_external_dataset.py data/external/moj-sdp/moj_sdp_train.json
    python scripts/import_external_dataset.py data/external/moj-sdp/moj_sdp_train.json --apply
    python scripts/import_external_dataset.py data/external/moj-sdp/moj_sdp_test.json --apply
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.schemas.model_schema import FEATURE_NAMES  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CSV_DIR = BASE_DIR / "data" / "external" / "moj-sdp"
DATASET_NAME = "moj-sdp-apache-commons"
SOURCE_VERSION = "MOJ_SDP@Apache-Commons-20projects"

# MOJ_SDP CSV 列名 -> 本系统 FEATURE_NAMES 键名（语义相同，仅顺序/命名差异）
_CSV_TO_SYS = {
    "la": "la", "ld": "ld", "lt": "lt",
    "nf": "nf", "nd": "nd", "ns": "ns",
    "entropy": "entropy", "nuc": "nuc", "age": "age",
    "ndev": "ndev", "exp": "exp", "rexp": "rexp", "sexp": "sexp",
}
_LABEL_COL = "is_buggy_commit"
_SEMANTIC_KEY = "codebert_cls"
_SEMANTIC_DIM = 768

_FILENAME_RE = re.compile(r"^(?P<project>.+)-(?P<split>train|test)\.csv$")


def parse_args():
    p = argparse.ArgumentParser(description="Convert MOJ_SDP CSVs to external-dataset JSON")
    p.add_argument("--csv-dir", default=str(DEFAULT_CSV_DIR),
                   help="MOJ_SDP CSV 所在目录（默认 data/external/moj-sdp）")
    p.add_argument("--max-projects", type=int, default=None,
                   help="只转换前 N 个项目（按文件名排序，便于先小批量验证）")
    return p.parse_args()


def _to_float(value) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 0.0
    # 外部数据偶发 NaN/Inf，统一归零，避免污染 JSON / 下游 numpy
    if f != f or f in (float("inf"), float("-inf")):
        return 0.0
    return f


def convert_csv(csv_path: Path) -> dict:
    """单个 CSV -> {project, split, samples, positive, negative, semantic_dim}。"""
    import pandas as pd

    m = _FILENAME_RE.match(csv_path.name)
    if not m:
        raise ValueError(f"文件名不符合 <project>-<train|test>.csv：{csv_path.name}")
    project, split = m.group("project"), m.group("split")

    df = pd.read_csv(csv_path)
    unnamed = [c for c in df.columns if str(c).startswith("Unnamed")]
    missing = [c for c in list(_CSV_TO_SYS) + [_LABEL_COL] if c not in df.columns]
    if missing:
        raise ValueError(f"{csv_path.name} 缺少必需列：{missing}")
    if len(unnamed) != _SEMANTIC_DIM:
        raise ValueError(
            f"{csv_path.name} 语义向量列数={len(unnamed)}，预期 {_SEMANTIC_DIM}"
        )

    samples = []
    positive = negative = 0
    named_cols = list(_CSV_TO_SYS)
    sem_cols = unnamed
    for idx, row in enumerate(df.itertuples(index=False, name=None)):
        row_map = dict(zip(df.columns, row))
        label = int(row_map[_LABEL_COL])
        if label == 1:
            positive += 1
        else:
            negative += 1

        features = {name: 0.0 for name in FEATURE_NAMES}
        for csv_key, sys_key in _CSV_TO_SYS.items():
            features[sys_key] = _to_float(row_map[csv_key])
        # 768 维预计算语义向量（MOJ_SDP 作者编码器产出，非本系统 codebert-base）
        features[_SEMANTIC_KEY] = [_to_float(row_map[c]) for c in sem_cols]

        samples.append({
            "project_name": project,
            # sample_id 含项目与官方 split，跨 train/test 与跨项目天然不冲突
            "sample_id": f"{project}#{split}#{idx:06d}",
            "label": label,
            # 该数据集不含 commit hash / message / diff 文本，无法回溯真实提交
            "features": features,
        })

    return {
        "project": project,
        "split": split,
        "samples": samples,
        "positive": positive,
        "negative": negative,
        "semantic_dim": len(sem_cols),
    }


def main():
    args = parse_args()
    csv_dir = Path(args.csv_dir)
    if not csv_dir.is_dir():
        print(f"[ERROR] CSV 目录不存在：{csv_dir}")
        sys.exit(2)

    csvs = sorted(csv_dir.glob("*.csv"))
    if args.max_projects is not None:
        projects = sorted({_FILENAME_RE.match(p.name).group("project")
                           for p in csvs if _FILENAME_RE.match(p.name)})[:args.max_projects]
        wanted = set(projects)
        csvs = [p for p in csvs
                if _FILENAME_RE.match(p.name) and _FILENAME_RE.match(p.name).group("project") in wanted]
    if not csvs:
        print(f"[ERROR] {csv_dir} 下没有 *-train.csv / *-test.csv")
        sys.exit(2)

    print("=" * 72)
    print(f"Convert MOJ_SDP -> external-dataset JSON  ({len(csvs)} files)")
    print("=" * 72)

    buckets = {"train": [], "test": []}
    report = {"generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              "dataset_name": DATASET_NAME, "source_version": SOURCE_VERSION,
              "csv_dir": str(csv_dir), "feature_dim_note": "15 JIT (2 zero-filled) + 768 external semantic",
              "projects": []}

    for csv_path in csvs:
        out = convert_csv(csv_path)
        buckets[out["split"]].extend(out["samples"])
        total = out["positive"] + out["negative"]
        rate = (out["positive"] / total * 100) if total else 0.0
        print(f"  {out['project']:24s} {out['split']:5s} "
              f"n={total:6d} defect={out['positive']:5d} ({rate:5.1f}%)")
        report["projects"].append({
            "project": out["project"], "split": out["split"],
            "total": total, "positive": out["positive"],
            "negative": out["negative"], "defect_rate": round(rate, 3),
        })

    for split, samples in buckets.items():
        if not samples:
            continue
        payload = {
            "dataset_name": DATASET_NAME,
            "source_version": SOURCE_VERSION,
            "notes": (
                "Commit-level JIT defect samples from HonglingXia/MOJ_SDP "
                "(Apache Commons 20 projects). features: 15 JIT metrics aligned "
                "with FEATURE_NAMES (complexity/method_count absent -> 0.0) plus "
                "'codebert_cls' 768-dim semantic embedding produced by the dataset "
                "authors (NOT this system's codebert-base CLS; do not mix into "
                "fusion_dataset.npz without re-encoding). No commit hash/message/diff."
            ),
            "samples": samples,
        }
        out_path = csv_dir / f"moj_sdp_{split}.json"
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        pos = sum(1 for s in samples if s["label"] == 1)
        print(f"\n[WRITE] {out_path.name}: {len(samples)} samples "
              f"(defect={pos}, normal={len(samples)-pos}, "
              f"size={out_path.stat().st_size / 1024 / 1024:.1f} MB)")

    grand = [s for xs in buckets.values() for s in xs]
    pos = sum(1 for s in grand if s["label"] == 1)
    report["total"] = len(grand)
    report["positive"] = pos
    report["negative"] = len(grand) - pos
    report_path = csv_dir / "moj_sdp_convert_report.json"
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"\nTOTAL: {len(grand)} samples (defect={pos}, normal={len(grand)-pos})")
    print(f"[REPORT] {report_path}")
    print("\nNext: python scripts/import_external_dataset.py "
          f"{csv_dir / 'moj_sdp_train.json'} [--apply]")


if __name__ == "__main__":
    main()
