"""Final Fusion 线上模型 Web 化训练（内部接口，X-Engine-Token 鉴权）。

挂载于 /internal 前缀（main.py 直接 include，不经 /api/engine 聚合）：
    POST /internal/fusion/train        后台线程执行 Final Fusion 训练
    GET  /internal/fusion/tasks/{id}   查询单个训练任务进度
    GET  /internal/fusion/tasks        最近训练任务列表

训练消费固定 data/fusion/fusion_dataset.npz + results/final_experiment_split.json
（783 维 = 15 JIT + 768 CodeBERT CLS，CodeBERT 编码已缓存在 npz 中，
重训无需重新编码），一次产出 LR / XGBOOST 两个候选并注册进 model_info
（is_default=0，训练≠上线，需管理员在 Server 端显式激活）。

同步语义：
    - POST 内完成训练前校验（数据集齐备 / 双类别 / MySQL 可连接与标签分布），
      不通过直接返回 code=400 + 明确原因，不启动线程；
    - 同一时刻仅允许一个融合训练任务（版本号 / 文件禁止并发竞争），
      重复发起返回 code=409。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.finetune.data_source import connect_db
from app.finetune.label_tools import audit_labels
from app.fusion.fusion_comparison import build_final_fusion_comparison
from app.fusion.fusion_data import FusionDataError, load_fusion_arrays
from app.fusion.fusion_trainer import (
    FusionTrainError,
    run_final_fusion,
)
from app.schemas.common import ApiResponse
from app.training.background_tasks import (
    BackgroundTaskStore,
    STATUS_FAILED,
    STATUS_SUCCESS,
)

router = APIRouter()
logger = get_logger(__name__)

TASK_KIND = "fusion_train"

STEPS = [
    {"key": "validating", "label": "训练前数据校验"},
    {"key": "loading_embeddings", "label": "加载数据集（CodeBERT 缓存编码）"},
    {"key": "training_lr", "label": "训练 Final Fusion-LR"},
    {"key": "evaluating_lr", "label": "评估 LR"},
    {"key": "registering_lr", "label": "保存并注册 LR 模型"},
    {"key": "training_xgb", "label": "训练 Final Fusion-XGBoost"},
    {"key": "evaluating_xgb", "label": "评估 XGBoost"},
    {"key": "registering_xgb", "label": "保存并注册 XGBoost 模型"},
    {"key": "finalizing", "label": "写入实验结果文件"},
]

store = BackgroundTaskStore(TASK_KIND)


# ---------------------------------------------------------------
# 训练前校验
# ---------------------------------------------------------------

def _precheck() -> dict:
    """训练前同步校验，失败抛异常（由端点转 code=400）。"""
    arrays = load_fusion_arrays()  # 维度 / NaN / split 一致性等硬校验
    dataset_stats = arrays.stats()
    for part in ("train", "val", "test"):
        dist = dataset_stats[part]
        if dist["defect"] == 0 or dist["normal"] == 0:
            raise FusionTrainError(
                f"{part} 段缺少正样本或负样本"
                f"（defect={dist['defect']}, normal={dist['normal']}），拒绝训练"
            )

    # model_info 注册依赖 MySQL 可写连接；标签分布随任务记录留存，不参与 npz 训练
    conn = connect_db()
    try:
        report = audit_labels(conn, persist=False)
    finally:
        conn.close()
    overall = report["overall"]
    label_stats = {
        "total": overall["total_rows"],
        "active": overall["is_deleted_0"],
        "positive": overall["defect_label_1"],
        "negative": overall["defect_label_0"],
        "unlabeled": overall["defect_label_null"],
        "bySource": report.get("by_label_source", {}),
    }
    if not label_stats["positive"] or not label_stats["negative"]:
        raise FusionTrainError(
            "MySQL commit_info 中缺少已标注正样本或负样本"
            f"（positive={label_stats['positive']}, "
            f"negative={label_stats['negative']}），拒绝训练"
        )
    return {"dataset": dataset_stats, "labels": label_stats}


# ---------------------------------------------------------------
# 后台执行
# ---------------------------------------------------------------

def _model_payload(rec) -> dict:
    return {
        "modelCode": rec.model_code,
        "modelName": rec.model_name,
        "modelVersion": rec.version,
        "modelType": rec.model_type,
        "framework": rec.framework,
        "modelInfoId": rec.model_info_id,
        "modelPath": rec.model_path,
        "trainSamples": rec.train_samples,
        "valSamples": rec.val_samples,
        "testSamples": rec.test_samples,
        "metrics": rec.metrics,
        "valMetrics": rec.val_metrics,
        "trainTimeMs": rec.train_time_ms,
    }


def _run_task(task_id: str, progress) -> None:
    """线程主体：训练 → best-effort 七模型对比 → 写终态。

    progress(stage, percent, message) 由 BackgroundTaskStore 注入。
    """
    conn = connect_db()
    try:
        out = run_final_fusion(conn=conn, register_db=True, progress_cb=progress)
    finally:
        conn.close()

    # 七模型对比文件是研究留存产物，缺失/失败不影响训练任务成功
    try:
        build_final_fusion_comparison(out["lr"], out["xgb"])
    except Exception as e:  # noqa: BLE001
        logger.warning("final fusion comparison export skipped: %s", e)

    experiment = out["experiment"]
    result = {
        "models": [_model_payload(out["lr"]), _model_payload(out["xgb"])],
        "sampleStatistics": experiment["sample_statistics"],
        "featureDimensions": experiment["feature_dimensions"],
        "runtimeSeconds": experiment["runtime_seconds"],
    }
    store.update(task_id, result=result)


# ---------------------------------------------------------------
# 端点
# ---------------------------------------------------------------

@router.post("/fusion/train", summary="启动 Final Fusion 后台训练")
def start_fusion_train() -> ApiResponse:
    active_id = store.find_active_id()
    if active_id:
        return ApiResponse(
            code=409,
            message=f"已有融合训练任务进行中（{active_id}），请等待其完成后再发起",
            data={"taskId": active_id},
        )

    try:
        stats = _precheck()
    except (FusionDataError, FusionTrainError) as e:
        logger.warning("fusion train precheck rejected: %s", e)
        return ApiResponse(code=400, message=f"训练前校验失败：{e}")
    except Exception as e:  # noqa: BLE001 - MySQL 不可达等环境问题
        logger.exception("fusion train precheck crashed")
        return ApiResponse(code=400, message=f"训练前校验失败：{e}")

    task = store.create(steps=STEPS, stats=stats)
    store.submit(task["task_id"],
                 lambda progress: _run_task(task["task_id"], progress))
    logger.info("fusion train task submitted: %s", task["task_id"])
    return ApiResponse(data={"taskId": task["task_id"], "status": task["status"]})


@router.get("/fusion/tasks/{task_id}", summary="查询 Final Fusion 训练任务")
def get_fusion_task(task_id: str) -> ApiResponse:
    task = store.get(task_id)
    if task is None or task.get("kind") != TASK_KIND:
        return ApiResponse(code=404, message=f"训练任务不存在：{task_id}")
    return ApiResponse(data=task)


@router.get("/fusion/tasks", summary="最近 Final Fusion 训练任务列表")
def list_fusion_tasks() -> ApiResponse:
    tasks = store.list(limit=20)
    return ApiResponse(data={"total": len(tasks), "tasks": tasks})
