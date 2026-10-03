"""统一实验数据：标签审计 + 统一样本清单（JIT 15 维 + CodeBERT 文本对齐）。

样本宇宙（universe）的唯一定义：
    commit_info.is_deleted = 0 AND defect_label IN (0, 1)

所有五个模型必须且只能使用这同一批样本；有效样本还必须同时具备
    - feature_data 中的 15 维 JIT 特征（XGBoost / fusion 需要）；
    - 非空 CodeBERT 文本（Semantic LR / Fine-tuning 需要）。
任一缺失的 commit 被计入过滤清单并从有效宇宙剔除（如实上报，不静默丢弃）。

本模块只读 MySQL，绝不写 defect_label。
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.core.logger import get_logger
from app.feature.feature_utils import DEFAULT_FEATURE_VERSION
from app.finetune.data_source import CommitSample, collect_dataset, connect_db
from app.finetune.label_tools import audit_labels
from app.retrain.retrain_config import (
    FINAL_LABEL_AUDIT_CSV,
    FINAL_LABEL_AUDIT_JSON,
)
from app.schemas.model_schema import FEATURE_NAMES

logger = get_logger(__name__)

# feature_data 列名（FEATURE_NAMES 中 complexity / method_count 同为列名）
_FEATURE_COLUMNS = tuple(FEATURE_NAMES)


class UnifiedDataError(RuntimeError):
    """统一数据构建失败（重复 id / 标签非法 / 无有效样本等）。"""


@dataclass
class UnifiedSample:
    """一条同时具备 JIT 特征与 CodeBERT 文本的有效样本。"""

    commit_id: int
    commit_hash: str
    project_id: int
    commit_time: Optional[str]
    label: int
    label_source: Optional[str]
    jit: np.ndarray  # shape=(15,)，顺序严格对齐 FEATURE_NAMES
    commit_sample: CommitSample

    @property
    def text(self) -> str:
        return self.commit_sample.text


@dataclass
class UnifiedBuildReport:
    total_labeled: int = 0
    valid_samples: int = 0
    positive: int = 0
    negative: int = 0
    missing_jit: List[int] = field(default_factory=list)
    empty_text: List[int] = field(default_factory=list)
    sanitized_jit_cells: int = 0
    label_sources: Dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "total_labeled": self.total_labeled,
            "valid_samples": self.valid_samples,
            "positive": self.positive,
            "negative": self.negative,
            "filtered_count": len(self.missing_jit) + len(self.empty_text),
            "missing_jit_feature_count": len(self.missing_jit),
            "missing_jit_feature_commit_ids": list(self.missing_jit),
            "empty_text_count": len(self.empty_text),
            "empty_text_commit_ids": list(self.empty_text),
            "sanitized_jit_cells": self.sanitized_jit_cells,
            "label_sources": dict(self.label_sources),
        }


def audit_fresh_labels(
    conn,
    *,
    persist: bool = True,
    json_path=FINAL_LABEL_AUDIT_JSON,
    csv_path=FINAL_LABEL_AUDIT_CSV,
) -> dict:
    """重新审计标签并写入本阶段新文件（不覆盖旧 results/label_audit.*）。"""
    return audit_labels(
        conn, persist=persist, json_path=json_path, csv_path=csv_path
    )


def fetch_feature_rows(conn) -> Dict[int, dict]:
    """读取 feature_data，按 commit_id 索引（15 维原始值）。

    只取当前特征版本（DEFAULT_FEATURE_VERSION）的行，与在线推理（FusionPredictor）
    及 Java 侧训练样本组装（ModelServiceImpl.buildSamples）保持同一特征口径；
    同一 commit 存在多版本（v1/v2...）时绝不跨版本混用（原实现按全表覆盖，
    胜出行不确定）。
    """
    cols = ", ".join(f"f.{c}" for c in _FEATURE_COLUMNS)
    sql = (
        f"SELECT f.commit_id AS commit_id, {cols} "
        "FROM feature_data f WHERE f.feature_version = %s ORDER BY f.commit_id"
    )
    with conn.cursor() as cur:
        cur.execute(sql, (DEFAULT_FEATURE_VERSION,))
        return {int(r["commit_id"]): r for r in cur.fetchall()}


def _jit_vector(feature_row: Optional[dict]) -> Tuple[np.ndarray, int]:
    """按 FEATURE_NAMES 固定顺序取 15 维；NaN/Inf 归零并计数。"""
    vec = np.array(
        [float(feature_row[c]) for c in _FEATURE_COLUMNS],
        dtype=np.float64,
    )
    bad = ~np.isfinite(vec)
    sanitized = int(bad.sum())
    if sanitized:
        vec[bad] = 0.0
    return vec, sanitized


def build_unified_samples(
    commit_samples: List[CommitSample],
    feature_rows: Dict[int, dict],
) -> Tuple[List[UnifiedSample], UnifiedBuildReport]:
    """纯内存装配（不访问 DB），便于单测与离线复用。

    输入：data_source.collect_dataset 产出的 CommitSample（label 已过滤）+
          feature_data 行字典。
    """
    report = UnifiedBuildReport(total_labeled=len(commit_samples))
    seen_ids = set()
    unified: List[UnifiedSample] = []

    for cs in commit_samples:
        cid = int(cs.commit_id)
        if cid in seen_ids:
            raise UnifiedDataError(f"commit_id 重复：{cid}（统一清单拒绝重复样本）")
        seen_ids.add(cid)

        if cs.label not in (0, 1):
            # 防御性：collect_dataset 只取 IN (0,1)，理论不可达
            raise UnifiedDataError(f"commit_id={cid} 标签非法：{cs.label}")

        feat = feature_rows.get(cid)
        if feat is None:
            report.missing_jit.append(cid)
            continue
        if not cs.text.strip():
            report.empty_text.append(cid)
            continue

        jit, sanitized = _jit_vector(feat)
        report.sanitized_jit_cells += sanitized
        unified.append(
            UnifiedSample(
                commit_id=cid,
                commit_hash=cs.commit_hash,
                project_id=cs.project_id,
                commit_time=cs.commit_time,
                label=int(cs.label),
                label_source=cs.label_source,
                jit=jit.astype(np.float32),
                commit_sample=cs,
            )
        )
        report.positive += int(cs.label == 1)
        report.negative += int(cs.label == 0)
        src = cs.label_source or "NULL"
        report.label_sources[src] = report.label_sources.get(src, 0) + 1

    unified.sort(key=lambda s: s.commit_id)
    report.valid_samples = len(unified)

    if not unified:
        raise UnifiedDataError("有效样本为空：无同时具备标签/JIT 特征/文本的 commit")
    if report.positive == 0 or report.negative == 0:
        raise UnifiedDataError(
            f"有效样本只含单一类别（positive={report.positive}, "
            f"negative={report.negative}），无法分层划分"
        )

    logger.info(
        "unified samples built: labeled=%d valid=%d pos=%d neg=%d "
        "missing_jit=%d empty_text=%d sanitized_cells=%d",
        report.total_labeled, report.valid_samples, report.positive,
        report.negative, len(report.missing_jit), len(report.empty_text),
        report.sanitized_jit_cells,
    )
    return unified, report


def load_unified_samples(
    conn=None,
) -> Tuple[List[UnifiedSample], UnifiedBuildReport, dict]:
    """从 DB 构建统一样本清单，返回 (samples, report, audit)。

    传入 conn 时复用该连接做 feature_data 查询；collect_dataset 内部
    自建只读连接拉取标签与文本（既有采集逻辑，含 Git 兜底）。
    """
    own_conn = None
    if conn is None:
        own_conn = connect_db()
        conn = own_conn
    try:
        audit = audit_fresh_labels(conn, persist=True)
        # 注意：collect_dataset 内部另建只读连接，不改任何数据
        commit_samples, _ds_report = collect_dataset(write=False)
        feature_rows = fetch_feature_rows(conn)
        unified, report = build_unified_samples(commit_samples, feature_rows)
    finally:
        if own_conn is not None:
            own_conn.close()
    return unified, report, audit
