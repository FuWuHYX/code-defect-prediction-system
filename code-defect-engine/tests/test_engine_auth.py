"""Engine 内部鉴权（X-Engine-Token）测试。

覆盖：
- 未携带 X-Engine-Token → 401 + ENGINE_UNAUTHORIZED
- 携带错误 token → 401
- 携带正确 token → 放行（业务正常返回）
- 健康检查免内部鉴权（供 Spring Boot / 探活使用）
- 未配置 ENGINE_INTERNAL_TOKEN 时（本地开发）不拦截

说明：tests/conftest.py 默认将 INTERNAL_TOKEN 置空以免既有接口测试全部 401，
本文件通过 monkeypatch 在单个用例内开启鉴权，不影响其他测试与生产配置。
"""

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from main import ENGINE_TOKEN_HEADER, app

client = TestClient(app)

TEST_TOKEN = "unit-test-engine-internal-token"

# 鉴权探针：模拟端点 /api/engine/predict 已下线，为中间件测试在真实 app 上
# 注册一个无副作用的轻量 POST 路由，验证「鉴权拦截 → 放行」行为。
PROBE_PATH = "/api/engine/_auth_probe"
PROBE_BODY = {"commit_hash": "a" * 40}


@app.post(PROBE_PATH)
def _auth_probe():
    return {"code": 200, "message": "ok", "data": {"commit_hash": PROBE_BODY["commit_hash"]}}


@pytest.fixture
def auth_enabled(monkeypatch):
    """开启内部鉴权（仅测试期内存生效，不改 .env）。"""
    monkeypatch.setattr(settings, "INTERNAL_TOKEN", TEST_TOKEN)
    return TEST_TOKEN


def test_missing_token_returns_401_engine_unauthorized(auth_enabled):
    resp = client.post(PROBE_PATH, json=PROBE_BODY)

    assert resp.status_code == 401
    body = resp.json()
    assert body["code"] == 401
    assert body["errorCode"] == "ENGINE_UNAUTHORIZED"
    assert body["data"] is None


def test_wrong_token_returns_401(auth_enabled):
    resp = client.post(
        PROBE_PATH,
        json=PROBE_BODY,
        headers={ENGINE_TOKEN_HEADER: "not-the-right-token"},
    )

    assert resp.status_code == 401
    assert resp.json()["errorCode"] == "ENGINE_UNAUTHORIZED"


def test_correct_token_passes_through(auth_enabled):
    resp = client.post(
        PROBE_PATH,
        json=PROBE_BODY,
        headers={ENGINE_TOKEN_HEADER: TEST_TOKEN},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 200
    assert body["data"]["commit_hash"] == "a" * 40


def test_health_check_is_exempt_from_internal_auth(auth_enabled):
    resp = client.get("/api/engine/health")

    assert resp.status_code == 200
    assert resp.json()["code"] == 200


def test_auth_disabled_when_token_not_configured(monkeypatch):
    """未配置 ENGINE_INTERNAL_TOKEN 但显式开启本地逃生开关：不拦截（仅本地开发）。"""
    monkeypatch.setattr(settings, "INTERNAL_TOKEN", "")
    monkeypatch.setattr(settings, "ALLOW_UNAUTHENTICATED", True)

    resp = client.post(PROBE_PATH, json=PROBE_BODY)

    assert resp.status_code == 200
    assert resp.json()["code"] == 200


def test_fail_closed_when_token_missing_and_escape_disabled(monkeypatch):
    """fail-closed：token 未配置且未显式开启逃生开关 → 503 拒绝，防止内部写接口裸奔。"""
    monkeypatch.setattr(settings, "INTERNAL_TOKEN", "")
    monkeypatch.setattr(settings, "ALLOW_UNAUTHENTICATED", False)

    resp = client.post(PROBE_PATH, json=PROBE_BODY)

    assert resp.status_code == 503
    body = resp.json()
    assert body["code"] == 503
    assert body["errorCode"] == "ENGINE_AUTH_NOT_CONFIGURED"
    assert body["data"] is None


def test_health_exempt_even_when_auth_not_configured(monkeypatch):
    """即使 fail-closed 生效，健康检查仍免鉴权（供 Spring Boot / 探活使用）。"""
    monkeypatch.setattr(settings, "INTERNAL_TOKEN", "")
    monkeypatch.setattr(settings, "ALLOW_UNAUTHENTICATED", False)

    resp = client.get("/api/engine/health")

    assert resp.status_code == 200
    assert resp.json()["code"] == 200
