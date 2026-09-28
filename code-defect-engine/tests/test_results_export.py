"""实验结果导出单元测试。

覆盖：JSON/CSV 文件生成、JSON 字段结构、CSV 行数与列内容、
指标缺失（单类别）时的空单元格、API 接口成功与失败响应。

运行：在 code-defect-engine 目录执行 pytest
"""

import csv
import json

from fastapi.testclient import TestClient

from app.model import results_exporter
from app.model.results_exporter import ResultsExportError, export_results
from app.schemas.results_schema import (
    DatasetStatistics,
    ExportMetrics,
    LabelStatistics,
    ModelExportItem,
    ResultsExportRequest,
    SplitStrategy,
)
from main import app


def _build_request(**overrides) -> ResultsExportRequest:
    """构造两条模型记录的合法导出请求。"""
    payload = dict(
        labelStatistics=LabelStatistics(
            total=500, labeled=64, unlabeled=436, positive=20,
            negative=44, temporary=0, bySource={"MANUAL": 64}),
        datasetStatistics=DatasetStatistics(
            samples=64, positive=20, negative=44,
            positiveRatio=0.3125, featureVersion="v1"),
        splitStrategy=SplitStrategy(
            method="TIME_BASED",
            description="按 Commit 时间升序，前80%训练/后20%测试",
            trainSize=51, testSize=13),
        featureVersion="v1",
        randomState=42,
        testSize=0.2,
        runTime="2026-09-26 21:00:00",
        models=[
            ModelExportItem(
                modelCode="xgboost-code", featureGroup="CODE", modelVersion="v3",
                splitMethod="TIME_BASED", trainSamples=51, testSamples=13,
                positive=20, negative=44,
                metrics=ExportMetrics(
                    accuracy=0.6, precision=0.333333, recall=0.333333,
                    f1=0.333333, rocAuc=0.733, prAuc=0.411,
                    confusionMatrix=[[10, 1], [4, 2]]),
                modelFilePath="models/xgboost-code_v3.json", trainTimeMs=120),
            ModelExportItem(
                modelCode="xgboost-history", featureGroup="HISTORY", modelVersion="v3",
                splitMethod="TIME_BASED", trainSamples=51, testSamples=13,
                positive=20, negative=44,
                # 单类别预测场景：指标为 null，CSV 应输出空单元格
                metrics=ExportMetrics(
                    accuracy=0.846154, precision=None, recall=None, f1=None,
                    rocAuc=0.567, prAuc=0.362, confusionMatrix=[[11, 0], [2, 0]]),
                modelFilePath="models/xgboost-history_v3.json", trainTimeMs=118),
        ],
    )
    payload.update(overrides)
    return ResultsExportRequest(**payload)


def test_export_writes_json_and_csv(monkeypatch, tmp_path):
    """导出生成两个文件，JSON 结构完整、CSV 一行一模型。"""
    monkeypatch.setattr(results_exporter, "RESULTS_DIR", tmp_path)

    result = export_results(_build_request())

    assert result.models_exported == 2
    assert result.json_path.endswith("baseline_experiment.json")
    assert result.csv_path.endswith("baseline_experiment.csv")

    # JSON 内容校验（camelCase 别名输出）
    data = json.loads((tmp_path / "baseline_experiment.json").read_text(encoding="utf-8"))
    assert data["labelStatistics"]["total"] == 500
    assert data["labelStatistics"]["bySource"] == {"MANUAL": 64}
    assert data["datasetStatistics"]["positiveRatio"] == 0.3125
    assert data["splitStrategy"]["method"] == "TIME_BASED"
    assert data["featureVersion"] == "v1"
    assert data["randomState"] == 42
    assert data["runTime"] == "2026-09-26 21:00:00"
    assert len(data["models"]) == 2
    assert data["models"][0]["modelCode"] == "xgboost-code"
    assert data["models"][0]["metrics"]["confusionMatrix"] == [[10, 1], [4, 2]]

    # CSV 内容校验（utf-8-sig 读取，表头 + 2 行模型）
    with (tmp_path / "baseline_experiment.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "model_code"
    assert len(rows) == 3
    assert rows[1][0] == "xgboost-code"
    assert rows[1][3] == "v3"
    assert rows[1][12] == "0.333333"
    # 单类别模型 precision/recall/f1 缺失 → 空单元格
    assert rows[2][0] == "xgboost-history"
    assert rows[2][12] == ""


def test_export_overwrites_previous_files(monkeypatch, tmp_path):
    """重复导出整体覆盖旧文件，内容始终对应最近一次实验。"""
    monkeypatch.setattr(results_exporter, "RESULTS_DIR", tmp_path)

    export_results(_build_request())
    request = _build_request()
    request.models = request.models[:1]
    request.run_time = "2026-09-26 22:00:00"
    export_results(request)

    data = json.loads((tmp_path / "baseline_experiment.json").read_text(encoding="utf-8"))
    assert data["runTime"] == "2026-09-26 22:00:00"
    assert len(data["models"]) == 1
    with (tmp_path / "baseline_experiment.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 2


def test_export_api_success(monkeypatch, tmp_path):
    """POST /api/engine/results/export 成功返回两个文件路径。"""
    monkeypatch.setattr(results_exporter, "RESULTS_DIR", tmp_path)
    client = TestClient(app)
    response = client.post("/api/engine/results/export", json=_build_request().model_dump(by_alias=True))

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    assert body["data"]["modelsExported"] == 2
    assert body["data"]["jsonPath"].endswith("baseline_experiment.json")
    assert body["data"]["csvPath"].endswith("baseline_experiment.csv")


def test_export_api_handles_disk_error(monkeypatch, tmp_path):
    """写盘异常时返回 code=500 + 中文原因，进程不崩溃。

    RESULTS_DIR 指向一个已存在的文件路径，mkdir 必然抛 OSError(FileExistsError)。
    """
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("block", encoding="utf-8")
    monkeypatch.setattr(results_exporter, "RESULTS_DIR", blocker)

    client = TestClient(app)
    response = client.post("/api/engine/results/export", json=_build_request().model_dump(by_alias=True))

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 500
    assert "实验结果" in body["message"]
    assert body["data"]["modelsExported"] == 0


def test_results_export_error_wraps_os_error(monkeypatch, tmp_path):
    """OSError 被包装为 ResultsExportError，不裸抛。"""
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("block", encoding="utf-8")
    monkeypatch.setattr(results_exporter, "RESULTS_DIR", blocker)

    try:
        export_results(_build_request())
        assert False, "should raise ResultsExportError"
    except ResultsExportError as e:
        assert "实验结果写入失败" in str(e)
