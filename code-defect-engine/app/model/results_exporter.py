"""实验结果导出服务。

将一次三组对比实验（标签统计 + 数据集统计 + 划分策略 + 各模型指标）落盘为：
    results/baseline_experiment.json —— 完整结构化结果（论文整理/复查用）
    results/baseline_experiment.csv  —— 每个模型一行（utf-8-sig，Excel 直接打开）

每次导出整体覆盖旧文件，保证文件内容始终对应最近一次正式实验。
"""

import csv
import json
from pathlib import Path

from app.core.logger import get_logger
from app.schemas.results_schema import (
    ExportMetrics,
    ResultsExportRequest,
    ResultsExportResult,
)

logger = get_logger(__name__)

# 引擎根目录下 results/，例如 results/baseline_experiment.json
RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"
JSON_NAME = "baseline_experiment.json"
CSV_NAME = "baseline_experiment.csv"

CSV_COLUMNS = [
    "model_code", "feature_group", "feature_version", "model_version",
    "split_method", "random_state", "test_size",
    "train_samples", "test_samples", "positive", "negative",
    "accuracy", "precision", "recall", "f1", "roc_auc", "pr_auc",
    "confusion_matrix", "model_file_path", "train_time_ms", "run_time",
]


class ResultsExportError(Exception):
    """实验结果导出失败（磁盘写入异常等），消息面向调用方。"""


def export_results(request: ResultsExportRequest) -> ResultsExportResult:
    """写出 JSON 与 CSV 两个结果文件并返回路径。"""
    try:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        json_path = RESULTS_DIR / JSON_NAME
        csv_path = RESULTS_DIR / CSV_NAME

        # JSON：完整 payload，camelCase 输出，便于与论文/前端口径一致
        payload = request.model_dump(mode="json", by_alias=True)
        json_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        # CSV：utf-8-sig，Excel 打开不乱码
        _write_csv(csv_path, request)

        logger.info("experiment results exported: json=%s csv=%s models=%d",
                    json_path, csv_path, len(request.models))
        return ResultsExportResult(
            json_path=str(json_path),
            csv_path=str(csv_path),
            models_exported=len(request.models),
        )
    except OSError as e:
        logger.exception("experiment results export failed")
        raise ResultsExportError(f"实验结果写入失败：{e}") from e


def _write_csv(path: Path, request: ResultsExportRequest) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_COLUMNS)
        for m in request.models:
            metrics: ExportMetrics = m.metrics
            writer.writerow([
                m.model_code,
                m.feature_group,
                request.feature_version,
                m.model_version,
                m.split_method,
                request.random_state,
                request.test_size,
                m.train_samples,
                m.test_samples,
                m.positive,
                m.negative,
                _fmt(metrics.accuracy),
                _fmt(metrics.precision),
                _fmt(metrics.recall),
                _fmt(metrics.f1),
                _fmt(metrics.roc_auc),
                _fmt(metrics.pr_auc),
                _fmt_confusion(metrics.confusion_matrix),
                m.model_file_path or "",
                m.train_time_ms,
                request.run_time,
            ])


def _fmt(value):
    """指标保留 6 位小数；缺失（如单类别测试集）输出空单元格。"""
    return "" if value is None else f"{value:.6f}"


def _fmt_confusion(cm):
    return "" if cm is None else json.dumps(cm, ensure_ascii=False)
