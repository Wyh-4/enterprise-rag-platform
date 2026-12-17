"""认证与权限端到端测试（api.yaml auth 组 + SECURITY §3/§4）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from server.tests.conftest import bearer, unique

_WORKSPACE = Path(__file__).resolve().parents[2]


def test_register_first_user_becomes_admin():
    """首用户自动 admin：子进程内独立数据目录验证（不污染共享进程状态）。"""
    script = """
import json
import os
import sys
import tempfile

os.environ["APP_DATA_DIR"] = tempfile.mkdtemp(prefix="rag-boot-") + "/data"
os.environ["DATABASE_URL"] = ""
os.environ["REGISTRATION_OPEN"] = "true"
os.environ["LLM_API_KEY"] = ""
os.environ["EMBEDDING_BASE_URL"] = ""

from fastapi.testclient import TestClient

from server.app.core.config import reset_settings_cache

reset_settings_cache()
from server.app.main import app

with TestClient(app) as client:
    resp = client.post(
        "/api/auth/register",
        json={"username": "bootuser1", "password": "BootPass123"},
    )
    body = resp.json()
    print(json.dumps({
        "status": resp.status_code,
        "role": body.get("user", {}).get("role"),
        "has_token": bool(body.get("access_token")),
    }))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(_WORKSPACE),
        timeout=180,
        env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, f"子进程失败：{result.stderr}"
    data = json.loads(result.stdout.strip().splitlines()[-1])
    assert data == {"status": 201, "role": "admin", "has_token": True}


def test_register_duplicate_username_409(client):
    username = unique("dup")
    payload = {"username": username, "password": "DupPass123"}
    assert client.post("/api/auth/register", json=payload).status_code == 201
    resp = client.post("/api/auth/register", json=payload)
    assert resp.status_code == 409
    assert resp.json()["code"] == "40901"


def test_register_username_pattern(client):
    resp = client.post("/api/auth/register", json={"username": "中文名", "password": "Pass12345"})
    assert resp.status_code == 400
    resp = client.post("/api/auth/register", json={"username": "a", "password": "Pass12345"})
    assert resp.status_code == 400


def test_login_success_and_me(client, admin):
    user = admin["user"]
    resp = client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": "AdminPass123"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["user"]["id"] == user["id"]
    me = client.get("/api/auth/me", headers=bearer(data["access_token"]))
    assert me.status_code == 200
    assert me.json()["username"] == user["username"]


def test_login_failure_uniform_message(client):
    for _attempt in range(3):
        resp = client.post(
            "/api/auth/login",
            json={"username": "no_such_user", "password": "WrongPass1"},
        )
        assert resp.status_code == 401
        assert resp.json()["code"] == "40101"
        assert resp.json()["message"] == "用户名或口令错误"
    resp = client.post(
        "/api/auth/login",
        json={"username": "no_such_user", "password": "WrongPass1"},
    )
    assert resp.status_code == 401  # 不存在与错误口令提示一致


def test_login_failure_cooldown_after_max(client, admin):
    user = admin["user"]
    from server.app.core.config import get_settings

    for _attempt in range(get_settings().login_max_failures):
        client.post("/api/auth/login", json={"username": user["username"], "password": "bad"})
    resp = client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": "AdminPass123"},
    )
    assert resp.status_code == 429
    assert resp.json()["code"] == "42901"


def test_refresh_rotation(client, admin):
    tokens = admin["tokens"]
    resp = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 200
    data = resp.json()
    assert data["access_token"] != tokens["access_token"]
    assert data["user"]["id"] == admin["user"]["id"]
    # 旧令牌已轮换作废 → 再次使用触发重用检测（40103）
    again = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert again.status_code == 401
    assert again.json()["code"] == "40103"


def test_refresh_bad_token(client):
    resp = client.post("/api/auth/refresh", json={"refresh_token": "bad-token"})
    assert resp.status_code == 401
    assert resp.json()["code"] == "40101"


def test_logout_revokes(client):
    user = client.post(
        "/api/auth/register",
        json={"username": unique("logout"), "password": "LogoutPass1"},
    ).json()
    resp = client.post("/api/auth/logout", json={"refresh_token": user["refresh_token"]})
    assert resp.status_code == 204
    after = client.post("/api/auth/refresh", json={"refresh_token": user["refresh_token"]})
    assert after.status_code == 401


def test_change_password_revokes_old_tokens(client):
    username = unique("changepw")
    tokens = client.post(
        "/api/auth/register",
        json={"username": username, "password": "OldPass1234"},
    ).json()
    headers = bearer(tokens["access_token"])
    resp = client.post(
        "/api/auth/change-password",
        json={"old_password": "OldPass1234", "new_password": "NewPass12345"},
        headers=headers,
    )
    assert resp.status_code == 204
    # 旧访问令牌仍有效期内可用，但刷新令牌全部吊销
    after = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert after.status_code == 401
    # 新口令可登录
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "NewPass12345"},
    )
    assert login.status_code == 200


def test_device_login_and_revoke(client):
    username = unique("device")
    client.post("/api/auth/register", json={"username": username, "password": "DevicePass1"})
    resp = client.post(
        "/api/auth/device-login",
        json={"username": username, "password": "DevicePass1",
              "device_id": "dev-001", "device_name": "办公室电脑"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["device_id"] == "dev-001"

    headers = bearer(data["access_token"])
    devices = client.get("/api/auth/devices", headers=headers)
    assert devices.status_code == 200
    assert any(item["device_id"] == "dev-001" for item in devices.json()["items"])

    revoked = client.delete("/api/auth/devices/dev-001", headers=headers)
    assert revoked.status_code == 204
    after = client.post("/api/auth/refresh", json={"refresh_token": data["refresh_token"]})
    assert after.status_code == 401
    assert after.json()["code"] == "40103"


def test_unauthorized_requests_401(client):
    assert client.get("/api/kb").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/admin/stats").status_code == 401
    resp = client.get("/api/kb", headers={"Authorization": "Bearer invalid.token.here"})
    assert resp.status_code == 401
    assert resp.json()["code"] == "40101"


def test_health_and_branding_public(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    branding = client.get("/api/system/branding")
    assert branding.status_code == 200
    data = branding.json()
    assert data["name"]
    assert data["theme_color"] == "#0F62FE"
    assert "favicon_url" in data  # 可空，缺失时前端回退默认图标


def test_cors_whitelist_only_when_configured(client, monkeypatch):
    """CORS 默认同源：未配置 CORS_ORIGINS 不挂载 CORSMiddleware（无任何 allow-origin 头）；
    配置白名单后仅白名单 Origin 获得 CORS 头（绝不默认 *）。"""
    # 默认（同源部署）：即便带 Origin 也不产生 CORS 响应头
    resp = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers

    from fastapi.testclient import TestClient

    from server.app.core.config import reset_settings_cache
    from server.app.main import create_app

    monkeypatch.setenv("CORS_ORIGINS", "https://web.example.com")
    reset_settings_cache()
    try:
        app2 = create_app()
        # 不进入 lifespan：避免共享 JobRunner 单例被第二实例的关闭钩子停掉
        client2 = TestClient(app2)
        allowed = client2.get("/api/health", headers={"Origin": "https://web.example.com"})
        assert allowed.headers.get("access-control-allow-origin") == "https://web.example.com"
        denied = client2.get("/api/health", headers={"Origin": "https://evil.example.com"})
        assert "access-control-allow-origin" not in denied.headers
        # 白名单外 Origin 发起预检也被拒绝（无 allow 头）
        preflight = client2.options(
            "/api/health",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in preflight.headers
    finally:
        monkeypatch.delenv("CORS_ORIGINS", raising=False)
        reset_settings_cache()


def test_openapi_docs_accessible(client):
    docs = client.get("/docs")
    assert docs.status_code == 200
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    for expected in ("/api/health", "/api/auth/login", "/api/kb", "/api/kb/{kb_id}/docs",
                     "/api/kb/{kb_id}/chat", "/api/admin/users", "/api/metrics"):
        assert expected in paths, f"缺少端点 {expected}"
