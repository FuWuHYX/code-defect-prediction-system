"""实验结果导出接口。

POST /api/engine/results/export
Spring Boot 三组对比实验完成后 best-effort 调用，
将标签统计、数据集统计、划分策略与三组模型指标落盘为
results/baseline_experiment.json 与 baseline_experiment.csv。
失败统一返回 HTTP 200 + body code=500 + 中文原因，不使进程崩溃。
"""

from fastapi import APIRouter

from app.core.logger import get_logger
from app.model.results_exporter import ResultsExportError, export_results
from app.schemas.common import ApiResponse
from app.schemas.results_schema import ResultsExportRequest, ResultsExportResult

router = APIRouter()
logger = get_logger(__name__)


@router.post("/export", response_model=ApiResponse[ResultsExportResult],
             summary="导出 Baseline 三组对比实验结果（JSON + CSV）")
def export(request: ResultsExportRequest) -> ApiResponse[ResultsExportResult]:
    try:
        return ApiResponse(data=export_results(request))
    except ResultsExportError as e:
        logger.warning("results export rejected: %s", e)
        return ApiResponse(code=500, message=str(e), data=_empty_result())
    except Exception as e:  # noqa: BLE001
        logger.exception("results export crashed")
        return ApiResponse(code=500, message=f"实验结果导出失败：{e}", data=_empty_result())


def _empty_result() -> ResultsExportResult:
    """失败时的骨架结果，保证响应结构稳定。"""
    return ResultsExportResult(jsonPath="", csvPath="", modelsExported=0)
