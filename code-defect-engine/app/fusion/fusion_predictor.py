"""Final Fusion 离线推理服务：commit_id → 783 维 → 缺陷概率 / 风险等级。

流程（全程只读，不写 prediction_result 或任何业务表）：
    1. commit_info + commit_file / 本地 Git 兜底构建 CodeBERT 文本
       （复用 finetune.data_source.build_single_commit_text）；
    2. feature_data 读取 15 维 JIT（FEATURE_NAMES 固定顺序）；
    3. semantic_cache 读取/生成 768 维 CodeBERT CLS embedding
       （缓存优先，未命中时懒加载冻结编码器，GPU 可用走 GPU）；
    4. hstack 为 783 维（JIT 在前、embedding 在后，与训练完全一致）；
    5. LR 走 joblib Pipeline（内含只在 train fit 的 StandardScaler）；
       XGBoost 直接吃原始尺度 783 维；
    6. 输出 prediction_label / defect_probability / normal_probability /
       risk_level（阈值集中在 fusion_config → finetune_config 单一来源）。

模型与编码器均懒加载，避免导入即占用内存 / 强依赖 GPU。
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from app.core.logger import get_logger

from app.feature.feature_utils import DEFAULT_FEATURE_VERSION
from app.finetune.data_source import build_single_commit_text, connect_db
from app.finetune.metrics import risk_level
from app.finetune.semantic_cache import get_or_generate_embeddings
from app.fusion.fusion_config import (
    DEFECT_DECISION_THRESHOLD,
    EMBEDDING_DIM,
    FINAL_FUSION_LR_CODE,
    FINAL_FUSION_LR_NAME,
    FINAL_FUSION_LR_STEM,
    FINAL_FUSION_XGB_CODE,
    FINAL_FUSION_XGB_NAME,
    FINAL_FUSION_XGB_STEM,
    FUSION_DIM,
    JIT_DIM,
    MODELS_DIR,
    RISK_HIGH_THRESHOLD,
    RISK_LOW_THRESHOLD,
)
from app.schemas.model_schema import FEATURE_NAMES

logger = get_logger(__name__)

_KINDS = ("lr", "xgboost")


class FusionInferenceError(RuntimeError):
    """Fusion 推理失败（缺模型 / 缺特征 / 维度异常 / 概率非法等）。

    error_code 为可枚举协议错误码，供在线接口原样返回给调用方，
    调用方按错误码驱动状态机，不依赖 message 文本匹配。
    """

    def __init__(self, message: str, error_code: str = "INFERENCE_ERROR"):
        super().__init__(message)
        self.error_code = error_code


@dataclass
class FusionPrediction:
    commit_id: int
    model_kind: str               # lr / xgboost
    model_name: str
    model_code: str
    model_version: str
    prediction_label: int         # 0=normal 1=defect
    defect_probability: float
    normal_probability: float
    risk_level: str               # LOW / MEDIUM / HIGH
    jit_dim: int
    embedding_dim: int
    fusion_dim: int
    diff_source: str
    text_chars: int
    embedding_cache_hit: bool
    sanitized_jit_cells: int


def latest_model_file(
    kind: str,
    models_dir: Path = MODELS_DIR,
) -> Path:
    """在 models 目录中找该类模型版本号最大的权重文件。"""
    if kind not in _KINDS:
        raise FusionInferenceError(
            f"未知模型类型：{kind}（可选 {_KINDS}）",
            error_code="MODEL_INVALID",
        )
    stem = FINAL_FUSION_LR_STEM if kind == "lr" else FINAL_FUSION_XGB_STEM
    ext = "joblib" if kind == "lr" else "json"
    pattern = re.compile(rf"{re.escape(stem)}_v(\d+)\.{ext}$", re.IGNORECASE)
    candidates = []
    models_dir = Path(models_dir)
    if models_dir.exists():
        for f in models_dir.iterdir():
            m = pattern.search(f.name)
            if m:
                candidates.append((int(m.group(1)), f))
    if not candidates:
        raise FusionInferenceError(
            f"未找到 {stem}_vN.{ext}，请先运行 Final Fusion 训练"
            f"（目录：{models_dir}）",
            error_code="MODEL_NOT_FOUND",
        )
    candidates.sort(key=lambda t: t[0])
    return candidates[-1][1]


def fetch_single_jit(conn, commit_id: int,
                     feature_version: str = DEFAULT_FEATURE_VERSION) -> Optional[dict]:
    """读取单个 commit 的 15 维 JIT。

    feature_version 由**模型自身**决定（.meta.json 的 feature_version，缺省回落
    DEFAULT_FEATURE_VERSION），保证「推理取数口径 = 训练取数口径」，与
    unified_data.fetch_feature_rows / Java buildSamples 的按版本过滤一致。
    不限定版本时，同一 commit 存在多版本会取到不确定的行。
    """
    cols = ", ".join(FEATURE_NAMES)
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {cols} FROM feature_data "
            "WHERE commit_id = %s AND feature_version = %s",
            (commit_id, feature_version),
        )
        return cur.fetchone()


def jit_vector_from_row(row: dict) -> Tuple[np.ndarray, int]:
    """按 FEATURE_NAMES 固定顺序构造 15 维；NaN/Inf 归零并计数。"""
    vec = np.array([float(row[c]) for c in FEATURE_NAMES], dtype=np.float64)
    bad = ~np.isfinite(vec)
    sanitized = int(bad.sum())
    if sanitized:
        vec[bad] = 0.0
    return vec.astype(np.float32), sanitized


class FusionPredictor:
    """Final Fusion 离线推理器（懒加载模型 / 编码器，全程只读）。"""

    def __init__(
        self,
        kind: str = "lr",
        model_path: Optional[str] = None,
        *,
        models_dir: Path = MODELS_DIR,
        encoder=None,
    ):
        if kind not in _KINDS:
            raise FusionInferenceError(
                f"未知模型类型：{kind}（可选 {_KINDS}）",
                error_code="MODEL_INVALID",
            )
        self.kind = kind
        self.models_dir = Path(models_dir)
        self.model_path = (
            Path(model_path) if model_path else latest_model_file(kind, models_dir)
        )
        if not self.model_path.exists():
            raise FusionInferenceError(
                f"模型文件不存在：{self.model_path}",
                error_code="MODEL_NOT_FOUND",
            )
        self._encoder = encoder
        self._model = None
        self._meta = None

        if kind == "lr":
            self.model_name = FINAL_FUSION_LR_NAME
            self.model_code = FINAL_FUSION_LR_CODE
        else:
            self.model_name = FINAL_FUSION_XGB_NAME
            self.model_code = FINAL_FUSION_XGB_CODE
        m = re.search(r"_v(\d+)\.(?:joblib|json)$", self.model_path.name, re.I)
        self.model_version = f"v{m.group(1)}" if m else "unknown"

    # -- 懒加载 --------------------------------------------------------

    def _ensure_model(self):
        if self._model is not None:
            return
        try:
            if self.kind == "lr":
                import joblib

                self._model = joblib.load(self.model_path)
            else:
                from xgboost import XGBClassifier

                model = XGBClassifier()
                model.load_model(str(self.model_path))
                self._model = model
        except FusionInferenceError:
            raise
        except Exception as e:
            raise FusionInferenceError(
                f"模型加载失败：{self.model_path}：{e}",
                error_code="MODEL_LOAD_ERROR",
            ) from e
        meta_path = self.model_path.with_suffix(".meta.json")
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as fh:
                    self._meta = json.load(fh)
            except (OSError, json.JSONDecodeError) as e:
                logger.warning("fusion meta load failed: %s", e)
        logger.info("fusion model loaded: %s", self.model_path)

    def _feature_version(self) -> str:
        """返回本模型训练时使用的特征版本（口径闭环的唯一来源）。

        取自模型 .meta.json 的 feature_version；旧模型缺该字段时回落
        DEFAULT_FEATURE_VERSION，行为与改造前一致。
        """
        self._ensure_model()
        meta = self._meta or {}
        version = meta.get("feature_version")
        return str(version) if version else DEFAULT_FEATURE_VERSION

    # -- 特征装配 ------------------------------------------------------

    def build_features(self, conn, commit_id: int):
        """返回 (X(1,783) float32, CommitSample, embedding_cache_hit, sanitized)。"""
        try:
            sample, _row = build_single_commit_text(conn, commit_id)
        except FusionInferenceError:
            raise
        except Exception as e:
            # commit 不存在 / 已删除等：data_source 抛 ValueError 等，统一协议化
            raise FusionInferenceError(
                f"commit_id={commit_id} 无法获取 Commit 数据：{e}",
                error_code="COMMIT_NOT_FOUND",
            ) from e

        feature_version = self._feature_version()
        feat_row = fetch_single_jit(conn, commit_id, feature_version)
        if feat_row is None:
            raise FusionInferenceError(
                f"commit_id={commit_id} 缺少 feature_data 15 维 JIT 特征"
                f"（feature_version={feature_version}）",
                error_code="FEATURE_NOT_FOUND",
            )
        jit, sanitized = jit_vector_from_row(feat_row)
        if jit.shape != (JIT_DIM,):
            raise FusionInferenceError(
                f"JIT 维度异常：expect ({JIT_DIM},) actual {jit.shape}",
                error_code="DIMENSION_MISMATCH",
            )

        try:
            emb, stats = get_or_generate_embeddings(
                [sample], encoder=self._encoder, expected_dim=EMBEDDING_DIM
            )
        except FusionInferenceError:
            raise
        except Exception as e:
            raise FusionInferenceError(
                f"CodeBERT embedding 生成失败：{e}",
                error_code="EMBEDDING_ERROR",
            ) from e
        emb = emb[0].astype(np.float32, copy=False)
        if emb.shape != (EMBEDDING_DIM,):
            raise FusionInferenceError(
                f"CodeBERT embedding 维度异常：expect ({EMBEDDING_DIM},) "
                f"actual {emb.shape}",
                error_code="DIMENSION_MISMATCH",
            )

        X = np.hstack([jit, emb]).astype(np.float32).reshape(1, -1)
        if X.shape != (1, FUSION_DIM):
            raise FusionInferenceError(
                f"Fusion 总维度异常：expect (1,{FUSION_DIM}) actual {X.shape}",
                error_code="DIMENSION_MISMATCH",
            )
        if not np.isfinite(X).all():
            raise FusionInferenceError(
                "拼接后特征存在 NaN/Inf，拒绝推理",
                error_code="NON_FINITE_FEATURE",
            )
        return X, sample, bool(stats.cache_hit), sanitized

    # -- 推理 ----------------------------------------------------------

    def _predict_proba(self, X: np.ndarray) -> float:
        self._ensure_model()
        proba = self._model.predict_proba(X)
        if proba.ndim != 2 or proba.shape[1] != 2:
            raise FusionInferenceError(f"模型概率输出形状非法：{proba.shape}")
        p = float(proba[0, 1])
        if not np.isfinite(p) or not 0.0 <= p <= 1.0:
            raise FusionInferenceError(f"缺陷概率越界/非法：{p}")
        return p

    def predict_commit_id(
        self,
        commit_id: int,
        conn=None,
    ) -> FusionPrediction:
        """对单个 commit 执行离线推理；传入 conn 时复用，否则自建只读连接。"""
        pred, _X = self.predict_with_features(commit_id, conn=conn)
        return pred

    def predict_with_features(
        self,
        commit_id: int,
        conn=None,
    ) -> Tuple["FusionPrediction", np.ndarray]:
        """同一次特征装配下返回 (预测结果, 783 维 X)。

        在线 SHAP 需要复用 X，避免重复取 Commit / JIT / embedding。
        传入 conn 时复用（不关闭），否则自建只读连接并关闭。
        """
        own_conn = None
        if conn is None:
            own_conn = connect_db()
            conn = own_conn
        try:
            X, sample, cache_hit, sanitized = self.build_features(conn, commit_id)
            p_defect = self._predict_proba(X)
        finally:
            if own_conn is not None:
                own_conn.close()

        p_normal = 1.0 - p_defect
        label = 1 if p_defect >= DEFECT_DECISION_THRESHOLD else 0
        prediction = FusionPrediction(
            commit_id=int(commit_id),
            model_kind=self.kind,
            model_name=self.model_name,
            model_code=self.model_code,
            model_version=self.model_version,
            prediction_label=label,
            defect_probability=round(p_defect, 6),
            normal_probability=round(p_normal, 6),
            risk_level=risk_level(
                p_defect, low=RISK_LOW_THRESHOLD, high=RISK_HIGH_THRESHOLD
            ),
            jit_dim=JIT_DIM,
            embedding_dim=EMBEDDING_DIM,
            fusion_dim=FUSION_DIM,
            diff_source=sample.diff_source,
            text_chars=sample.text_chars,
            embedding_cache_hit=cache_hit,
            sanitized_jit_cells=sanitized,
        )
        return prediction, X
