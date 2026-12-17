"""管理端测试（api.yaml admin 组）：用户管理、统计、审计、设置打码、任务列表。"""

from __future__ import annotations

from server.tests.conftest import create_kb, make_txt, unique, upload_and_wait


def test_admin_users_crud(client, admin):
    # 创建
    created = client.post(
        "/api/admin/users",
        json={"username": unique("managed"), "password": "ManagedPass1", "role": "member"},
        headers=admin["headers"],
    )
    assert created.status_code == 201
    user_id = created.json()["id"]

    # 列表
    listed = client.get("/api/admin/users", headers=admin["headers"])
    assert listed.status_code == 200
    assert listed.json()["total"] >= 2

    # 改角色
    updated = client.patch(
        f"/api/admin/users/{user_id}", json={"role": "admin"}, headers=admin["headers"]
    )
    assert updated.status_code == 200
    assert updated.json()["role"] == "admin"

    # 禁用 → 该用户令牌失效
    login = client.post(
        "/api/auth/login",
        json={"username": created.json()["username"], "password": "ManagedPass1"},
    ).json()
    disabled = client.patch(
        f"/api/admin/users/{user_id}", json={"is_active": False}, headers=admin["headers"]
    )
    assert disabled.status_code == 200
    me = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {login['access_token']}"}
    )
    assert me.status_code == 401
    assert me.json()["code"] == "40103"

    # 重置口令
    reset = client.post(
        f"/api/admin/users/{user_id}/reset-password",
        json={"new_password": "ResetPass123"},
        headers=admin["headers"],
    )
    assert reset.status_code == 204

    # 删除
    deleted = client.delete(f"/api/admin/users/{user_id}", headers=admin["headers"])
    assert deleted.status_code == 204


def test_admin_cannot_delete_self(client, admin):
    resp = client.delete(f"/api/admin/users/{admin['user']['id']}", headers=admin["headers"])
    assert resp.status_code == 403


def test_admin_cannot_demote_self(client, admin):
    resp = client.patch(
        f"/api/admin/users/{admin['user']['id']}", json={"role": "member"},
        headers=admin["headers"],
    )
    assert resp.status_code == 403


def test_admin_stats(client, admin):
    create_kb(client, admin["headers"])
    resp = client.get("/api/admin/stats", headers=admin["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["users_total"] >= 1
    assert data["kb_total"] >= 1
    assert data["server"]["version"] == "1.0.0"
    assert data["server"]["uptime_seconds"] >= 0


def test_admin_audit_query_and_export(client, admin):
    resp = client.get("/api/admin/audit", headers=admin["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1  # 注册即审计
    actions = {item["action"] for item in data["items"]}
    assert "register" in actions or "kb_created" in actions

    exported = client.get("/api/admin/audit/export", headers=admin["headers"])
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    assert "action" in exported.text

    filtered = client.get("/api/admin/audit?action=register", headers=admin["headers"])
    assert filtered.status_code == 200
    assert all(item["action"] == "register" for item in filtered.json()["items"])


def test_admin_settings_encrypt_and_mask(client, admin):
    resp = client.put(
        "/api/admin/settings",
        json={"llm_api_key": "sk-secret-abcdef", "brand_name": "测试品牌"},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["llm_api_key_masked"] == "sk-***cdef"
    assert "sk-secret-abcdef" not in resp.text
    assert data["brand_name"] == "测试品牌"

    # 落库为 Fernet 密文
    from server.app.db.models import Setting
    from server.app.db.session import SessionLocal

    with SessionLocal() as session:
        row = session.get(Setting, "llm_api_key")
        assert row is not None and row.is_secret
        assert row.value.startswith("enc$")
        assert "sk-secret" not in row.value

    # 品牌名设置即时生效
    branding = client.get("/api/system/branding")
    assert branding.json()["name"] == "测试品牌"


def test_admin_settings_validation(client, admin):
    resp = client.put(
        "/api/admin/settings",
        json={"max_upload_mb": 100000},
        headers=admin["headers"],
    )
    assert resp.status_code == 400


def test_admin_jobs_list(client, admin):
    kb = create_kb(client, admin["headers"])
    upload_and_wait(client, admin["headers"], kb["id"], *make_txt())
    resp = client.get("/api/admin/jobs", headers=admin["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 2  # ingest_doc + rebuild_index
    kinds = {item["kind"] for item in data["items"]}
    assert "rebuild_index" in kinds
    done = [item for item in data["items"] if item["status"] == "done"]
    assert all(item["progress"] == 100 for item in done)


def test_admin_metrics_endpoint(client, admin):
    resp = client.get("/api/metrics", headers=admin["headers"])
    assert resp.status_code == 200
    text = resp.text
    assert "process_resident_memory_bytes" in text
    assert "http_requests_total" in text
    assert "ws_connections_active" in text
    assert "rate_limit_rejections_total" in text
