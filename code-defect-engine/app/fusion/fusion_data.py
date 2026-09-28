"""加载并校验 783 维 fusion_dataset.npz，输出按固化 split 切分的矩阵。

唯一数据来源：
    data/fusion/fusion_dataset.npz          特征 / 标签 / split 标签
    results/final_experiment_split.json     train/val/test commit ids

禁止重新划分数据。加载时硬性校验（任一失败直接报错）：
    - JIT=15、CodeBERT embedding=768、fusion=783；
    - hstack 与两个子矩阵逐列一致；
    - 无 NaN / Infinity；
    - 无重复 commit_id；
    - label 仅 {0,1}，无缺失；
    - npz split 标签与 split json 三段 id 集合一致；
    - train/val/test 两两不交且并集等于全样本。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from app.core.logger import get_logger
from app.finetune.split_manifest import load_split_ids
from app.retrain.final_split import assert_no_leakage
from app.retrain.retrain_config import (
    EMBEDDING_DIM,
    FINAL_SPLIT_JSON,
    FUSION_DIM,
    FUSION_NPZ,
    JIT_DIM,
)

logger = get_logger(__name__)

VALID_TAGS = ("train", "val", "test")


class FusionDataError(RuntimeError):
    """fusion 数据加载 / 质检失败。"""


@dataclass
class FusionArrays:
    """npz 的内存视图；特征行序与 npz 一致（段内 commit_id 升序）。"""

    commit_ids: np.ndarray          # (n,) int64
    labels: np.ndarray              # (n,) int64，0/1
    split_tags: np.ndarray          # (n,) "<U8"，train/val/test
    jit: np.ndarray                 # (n, 15) float32
    embeddings: np.ndarray          # (n, 768) float32
    X: np.ndarray                   # (n, 783) float32 = [jit | embeddings]
    ids_by_split: Dict[str, List[int]]

    def _part(self, tag: str):
        idx = np.where(self.split_tags == tag)[0]
        return idx

    @property
    def train_idx(self) -> np.ndarray:
        return self._part("train")

    @property
    def val_idx(self) -> np.ndarray:
        return self._part("val")

    @property
    def test_idx(self) -> np.ndarray:
        return self._part("test")

    def xy(self, tag: str):
        idx = self._part(tag)
        return self.X[idx], self.labels[idx]

    def stats(self) -> dict:
        def dist(tag: str) -> dict:
            y = self.labels[self._part(tag)]
            defect = int((y == 1).sum())
            return {"total": int(len(y)), "normal": int(len(y) - defect),
                    "defect": defect}

        return {
            "total": int(len(self.labels)),
            "normal": int((self.labels == 0).sum()),
            "defect": int((self.labels == 1).sum()),
            "train": dist("train"),
            "val": dist("val"),
            "test": dist("test"),
        }


def _validate_matrices(
    commit_ids: np.ndarray,
    labels: np.ndarray,
    tags: np.ndarray,
    jit: np.ndarray,
    emb: np.ndarray,
    X: np.ndarray,
) -> None:
    n = len(commit_ids)
    if jit.shape != (n, JIT_DIM):
        raise FusionDataError(f"JIT 维度异常：expect (n,{JIT_DIM}) actual {jit.shape}")
    if emb.shape != (n, EMBEDDING_DIM):
        raise FusionDataError(
            f"CodeBERT embedding 维度异常：expect (n,{EMBEDDING_DIM}) actual {emb.shape}"
        )
    if X.shape != (n, FUSION_DIM):
        raise FusionDataError(
            f"Fusion 总维度异常：expect (n,{FUSION_DIM}) actual {X.shape}"
        )
    # equal_nan=True：拼接一致性只看结构，NaN 交给下面的有限性检查
    if not (np.array_equal(X[:, :JIT_DIM], jit, equal_nan=True)
            and np.array_equal(X[:, JIT_DIM:], emb, equal_nan=True)):
        raise FusionDataError("fusion_features 与 [jit | embedding] 拼接内容不一致")

    bad_jit = int((~np.isfinite(jit)).sum())
    bad_emb = int((~np.isfinite(emb)).sum())
    bad_x = int((~np.isfinite(X)).sum())
    if bad_jit or bad_emb or bad_x:
        raise FusionDataError(
            f"存在 NaN/Inf：jit_cells={bad_jit} embedding_cells={bad_emb} "
            f"fusion_cells={bad_x}"
        )

    dup = n - len(set(commit_ids.tolist()))
    if dup:
        raise FusionDataError(f"存在重复 commit_id：{dup} 个")
    illegal = [int(v) for v in np.unique(labels) if int(v) not in (0, 1)]
    if illegal:
        raise FusionDataError(f"存在缺失/非法 label：{illegal}")

    unknown = sorted(set(tags.tolist()) - set(VALID_TAGS))
    if unknown:
        raise FusionDataError(f"存在未知 split 标签：{unknown}")
    for tag in VALID_TAGS:
        if int((tags == tag).sum()) == 0:
            raise FusionDataError(f"{tag} 段为空，拒绝训练/评估")

    # embedding 全零行视为缺失向量
    zero_rows = int((np.abs(emb).sum(axis=1) == 0).sum())
    if zero_rows:
        raise FusionDataError(f"存在疑似缺失的全零 embedding 行：{zero_rows} 个")


def load_fusion_arrays(
    npz_path: Path = FUSION_NPZ,
    split_json: Optional[Path] = FINAL_SPLIT_JSON,
    *,
    validate: bool = True,
) -> FusionArrays:
    """加载 npz 并按固化 split 装配；validate=False 仅供测试构造对照。"""
    npz_path = Path(npz_path)
    if not npz_path.exists():
        raise FusionDataError(f"fusion 数据文件不存在：{npz_path}")

    with np.load(npz_path, allow_pickle=False) as data:
        commit_ids = np.asarray(data["commit_ids"], dtype=np.int64)
        labels = np.asarray(data["labels"], dtype=np.int64)
        tags = np.asarray(data["split"]).astype("<U8")
        jit = np.asarray(data["jit_features"], dtype=np.float32)
        emb = np.asarray(data["codebert_embeddings"], dtype=np.float32)
        X = np.asarray(data["fusion_features"], dtype=np.float32)

    ids_by_split: Dict[str, List[int]] = {
        tag: sorted(int(v) for v in commit_ids[tags == tag].tolist())
        for tag in VALID_TAGS
    }

    if validate:
        _validate_matrices(commit_ids, labels, tags, jit, emb, X)

        # npz 段 id 必须与固化 split manifest 完全一致（禁止重新划分）
        if split_json is not None:
            split_json = Path(split_json)
            if not split_json.exists():
                raise FusionDataError(f"split manifest 不存在：{split_json}")
            manifest_ids = load_split_ids(split_json)
            for tag in VALID_TAGS:
                want = sorted(int(v) for v in manifest_ids[tag])
                if ids_by_split[tag] != want:
                    raise FusionDataError(
                        f"npz 的 {tag} 段与 {split_json.name} 不一致"
                        f"（npz={len(ids_by_split[tag])} manifest={len(want)}），"
                        "禁止重新划分数据"
                    )
            assert_no_leakage(manifest_ids, commit_ids.tolist())

    logger.info(
        "fusion arrays loaded: %s shape=%s split=%s",
        npz_path.name, X.shape,
        {k: len(v) for k, v in ids_by_split.items()},
    )
    return FusionArrays(
        commit_ids=commit_ids, labels=labels, split_tags=tags,
        jit=jit, embeddings=emb, X=X, ids_by_split=ids_by_split,
    )
