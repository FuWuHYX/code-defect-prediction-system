"""健康检查接口测试。

运行：在项目根目录执行 pytest
"""

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_health_returns_200_and_up():
    """GET /api/engine/health 必须返回 200 且 status=UP。"""
    response = client.get("/api/engine/health")

    # HTTP 状态码为 200
    assert response.status_code == 200

    body = response.json()
    # 统一返回结构
    assert body["code"] == 200
    assert body["message"] == "success"
    # 服务标识与健康状态
    assert body["data"]["service"] == "code-defect-engine"
    assert body["data"]["status"] == "UP"
