"""在线预测默认 Final Fusion 模型解析（只读 model_info，不硬编码模型路径）。

选择策略（与需求一致）：
    1. 仅在 model_type='FUSION'、status=1 的 Final Fusion 模型
       （FINAL_FUSION_LR / FINAL_FUSION_XGBOOST）中选择；
       历史遗留的同名 FUSION 占位模型（如 fusion_model/*.pt）不参与，
       因为它们不是 783 维 Final Fusion 产物，FusionPredictor 无法加载；
    2. 优先 is_default=1；
    3. 否则选择 id 最大（最新注册）的启用模型；
    4. file_path 指向的文件必须存在，缺失则跳过继续找下一候选。

Engine 对 model_info 仅做只读 SELECT；prediction_result 一律由 Spring Boot 写入。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.fusion.fusion_config import (
    FINAL_FUSION_LR_CODE,
    FINAL_FUSION_XGB_CODE,
)
from app.fusion.fusion_predictor import FusionInferenceError

logger = get_logger(__name__)

_CODE_TO_KIND = {
    FINAL_FUSION_LR_CODE: "lr",
    FINAL_FUSION_XGB_CODE: "xgboost",
}


@dataclass
class ResolvedFusionModel:
    """解析得到的默认 Fusion 模型。"""

    model_id: int
    model_code: str
    model_version: str
    model_name: str
    file_path: Path
    kind: str            # lr / xgboost
    is_default: bool


def _row_to_candidate(row: dict) -> Optional[ResolvedFusionModel]:
    code = (row.get("model_code") or "").strip()
    kind = _CODE_TO_KIND.get(code)
    if kind is None:
        return None
    raw_path = row.get("file_path")
    if not raw_path:
        logger.warning("model_info id=%s file_path 为空，跳过", row.get("id"))
        return None
    path = Path(raw_path)
    if not path.exists():
        logger.warning(
            "model_info id=%s file_path 不存在，跳过：%s", row.get("id"), path
        )
        return None
    return ResolvedFusionModel(
        model_id=int(row["id"]),
        model_code=code,
        model_version=str(row.get("model_version") or "unknown"),
        model_name=str(row.get("model_name") or code),
        file_path=path,
        kind=kind,
        is_default=int(row.get("is_default") or 0) == 1,
    )


def resolve_default_fusion_model(
    conn=None,
) -> ResolvedFusionModel:
    """按 is_default→最新 的顺序解析当前启用的 Final Fusion 模型。

    传入 conn 时复用，否则自建只读连接并关闭。
    """
    own_conn = None
    if conn is None:
        own_conn = connect_db()
        conn = own_conn
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, model_name, model_code, model_version, file_path,
                       is_default, status
                FROM model_info
                WHERE model_type = 'FUSION'
                  AND status = 1
                  AND model_code IN (%s, %s)
                ORDER BY is_default DESC, id DESC
                """,
                (FINAL_FUSION_LR_CODE, FINAL_FUSION_XGB_CODE),
            )
            rows = cur.fetchall()
    finally:
        if own_conn is not None:
            own_conn.close()

    if not rows:
        raise FusionInferenceError(
            "model_info 中没有启用状态的 Final Fusion 模型"
            "（FINAL_FUSION_LR / FINAL_FUSION_XGBOOST），请先运行 Final Fusion 训练",
            error_code="MODEL_NOT_FOUND",
        )

    candidates = []
    for row in rows:
        candidate = _row_to_candidate(row)
        if candidate is not None:
            candidates.append(candidate)

    if not candidates:
        raise FusionInferenceError(
            "启用的 Final Fusion 模型文件均不存在或路径为空，请检查 model_info.file_path",
            error_code="MODEL_NOT_FOUND",
        )

    # SQL 已按 is_default DESC, id DESC 排序；第一个可用候选即目标
    chosen = candidates[0]
    logger.info(
        "resolved default fusion model: id=%s code=%s version=%s default=%s path=%s",
        chosen.model_id, chosen.model_code, chosen.model_version,
        chosen.is_default, chosen.file_path,
    )
    return chosen
