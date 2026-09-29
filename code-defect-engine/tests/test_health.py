"""健康检查接口测试。

运行：在项目根目录执行 pytest
"""

from fastapi.testclient import TestClient

from app.core.config import settings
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


def test_health_reports_llm_configured_boolean_without_leaking_key():
    """health 必须回传 llm_configured 布尔（与配置一致），且不泄露 Key 本身。"""
    body = client.get("/api/engine/health").json()
    data = body["data"]

    assert isinstance(data["llm_configured"], bool)
    assert data["llm_configured"] == bool((settings.LLM_API_KEY or "").strip())
    # 敏感配置绝不出现在健康响应中
    raw = client.get("/api/engine/health").text
    if settings.LLM_API_KEY:
        assert settings.LLM_API_KEY not in raw
    assert "api_key" not in raw.lower()
