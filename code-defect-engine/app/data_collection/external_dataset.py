"""公开缺陷数据集导入接口（扩展扩展点，当前阶段不拼入训练宇宙）。

设计：
    - 外部样本写入独立表 external_dataset_sample，绝不写 commit_info /
      defect_label，绝不覆盖现有标签；
    - 每条样本记录 dataset_name / project_name / sample_id /
      label_source='DATASET' / source_version，唯一键 (dataset_name, sample_id)；
    - 非 commit-level JIT 数据（无 15 维特征或无 CodeBERT 文本）只入库留档，
      由后续 Dataset Builder 按需评估是否可用，绝不强行与当前模型拼接；
    - 默认 dry-run，--apply 才写库；输出 results/external_dataset_import_report.json。

输入 JSON 格式：
    {
      "dataset_name": "promise-jureczko-xxx",
      "source_version": "2026-09",
      "notes": "可选说明",
      "samples": [
        {"project_name": "camel", "sample_id": "camel-1",
         "label": 1,
         "commit_message": "可选", "diff_text": "可选",
         "features": {"la": 1.0, ...}  // 可选：15 维 JIT 特征（键=FEATURE_NAMES）
        }, ...
      ]
    }
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from app.core.logger import get_logger

logger = get_logger(__name__)

EXTERNAL_IMPORT_REPORT = Path(__import__("os").getenv(
    "EXTERNAL_DATASET_REPORT",
    str(Path(__import__("app.core.config", fromlist=["BASE_DIR"]).BASE_DIR)
        / "results" / "external_dataset_import_report.json"),
))

LABEL_SOURCE_DATASET = "DATASET"


class ExternalDatasetError(ValueError):
    """外部数据集文件非法。"""


@dataclass
class ExternalPlan:
    dataset_name: str = ""
    source_version: str = ""
    total: int = 0
    valid: int = 0
    invalid: int = 0
    with_features: int = 0
    with_text: int = 0
    duplicate_in_file: int = 0
    to_insert: List[dict] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "dataset_name": self.dataset_name,
            "source_version": self.source_version,
            "total": self.total,
            "valid": self.valid,
            "invalid": self.invalid,
            "with_features": self.with_features,
            "with_text": self.with_text,
            "duplicate_in_file": self.duplicate_in_file,
            "to_insert": len(self.to_insert),
            "errors": len(self.errors),
        }


def validate_payload(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise ExternalDatasetError("数据集文件必须是 JSON 对象")
    name = str(payload.get("dataset_name") or "").strip()
    if not name:
        raise ExternalDatasetError("缺少 dataset_name")
    samples = payload.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ExternalDatasetError("缺少非空 samples 列表")


def build_import_plan(payload: dict) -> ExternalPlan:
    """只读校验并分类；label 只接受 0/1；sample_id 必填。"""
    validate_payload(payload)
    plan = ExternalPlan(
        dataset_name=str(payload["dataset_name"]).strip(),
        source_version=str(payload.get("source_version") or "").strip(),
    )
    seen: set = set()
    for i, raw in enumerate(payload.get("samples", []), 1):
        plan.total += 1
        if not isinstance(raw, dict):
            plan.invalid += 1
            plan.errors.append(f"sample#{i}: not an object")
            continue
        sample_id = str(raw.get("sample_id") or "").strip()
        label = raw.get("label")
        if not sample_id:
            plan.invalid += 1
            plan.errors.append(f"sample#{i}: missing sample_id")
            continue
        if label not in (0, 1, "0", "1"):
            plan.invalid += 1
            plan.errors.append(f"sample#{i} {sample_id}: label must be 0/1")
            continue
        key = (plan.dataset_name, sample_id)
        if key in seen:
            plan.duplicate_in_file += 1
            continue
        seen.add(key)

        features = raw.get("features")
        message = raw.get("commit_message")
        diff = raw.get("diff_text")
        if isinstance(features, dict) and features:
            plan.with_features += 1
        if (str(message or "").strip() or str(diff or "").strip()):
            plan.with_text += 1
        plan.valid += 1
        plan.to_insert.append({
            "dataset_name": plan.dataset_name,
            "project_name": str(raw.get("project_name") or "").strip()[:100],
            "sample_id": sample_id[:200],
            "label": int(label),
            "label_source": LABEL_SOURCE_DATASET,
            "source_version": plan.source_version,
            "commit_message": str(message) if message is not None else None,
            "diff_text": str(diff) if diff is not None else None,
            "features_json": (
                json.dumps(features, ensure_ascii=False)
                if isinstance(features, dict) and features else None
            ),
        })
    return plan


def ensure_table(conn) -> None:
    """创建 external_dataset_sample（幂等）；与 commit_info 完全隔离。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS external_dataset_sample (
                id             BIGINT PRIMARY KEY AUTO_INCREMENT,
                dataset_name   VARCHAR(150) NOT NULL,
                project_name   VARCHAR(100) DEFAULT NULL,
                sample_id      VARCHAR(200) NOT NULL,
                label          TINYINT      NOT NULL,
                label_source   VARCHAR(50)  NOT NULL DEFAULT 'DATASET',
                source_version VARCHAR(50)  DEFAULT NULL,
                commit_message TEXT         NULL,
                diff_text      LONGTEXT     NULL,
                features_json  JSON         NULL,
                created_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uk_external_sample (dataset_name, sample_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
              COMMENT='外部公开缺陷数据集样本（与 commit_info 隔离）'
            """
        )
    conn.commit()


def apply_plan(conn, plan: ExternalPlan) -> int:
    """INSERT IGNORE 逐条写入；返回实际新增条数。"""
    inserted = 0
    with conn.cursor() as cur:
        for row in plan.to_insert:
            cur.execute(
                """
                INSERT IGNORE INTO external_dataset_sample
                  (dataset_name, project_name, sample_id, label, label_source,
                   source_version, commit_message, diff_text, features_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    row["dataset_name"], row["project_name"], row["sample_id"],
                    row["label"], row["label_source"], row["source_version"],
                    row["commit_message"], row["diff_text"], row["features_json"],
                ),
            )
            inserted += cur.rowcount
    conn.commit()
    return inserted


def write_report(plan: ExternalPlan, *, mode: str, inserted: int,
                 path: Optional[Path] = None) -> Path:
    path = Path(path or EXTERNAL_IMPORT_REPORT)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "label_policy": (
            "external samples go to external_dataset_sample only; "
            "commit_info labels untouched"
        ),
        "summary": plan.summary(),
        "inserted": inserted,
        "errors": plan.errors[:100],
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    logger.info("external dataset report: %s", path)
    return path
