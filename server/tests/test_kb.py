"""知识库与角色权限测试（api.yaml kb 组；owner/admin/editor/viewer/member 权限矩阵）。"""

from __future__ import annotations

from server.tests.conftest import create_kb, register_user, unique


def test_create_and_get_kb(client, admin):
    kb = create_kb(client, admin["headers"])
    assert kb["my_role"] == "owner"
    assert kb["index_status"] == "empty"

    resp = client.get(f"/api/kb/{kb['id']}", headers=admin["headers"])
    assert resp.status_code == 200
    assert resp.json()["name"] == kb["name"]


def test_create_kb_name_conflict(client, admin):
    name = unique("冲突库")
    create_kb(client, admin["headers"], name=name)
    resp = client.post("/api/kb", json={"name": name}, headers=admin["headers"])
    assert resp.status_code == 409
    assert resp.json()["code"] == "40902"


def test_list_kbs_pagination(client, admin):
    names = [unique("分页库") for _ in range(3)]
    for name in names:
        create_kb(client, admin["headers"], name=name)
    resp = client.get("/api/kb?page=1&page_size=2", headers=admin["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["page_size"] == 2
    assert data["total"] >= 3
    assert len(data["items"]) == 2


def test_patch_kb(client, admin):
    kb = create_kb(client, admin["headers"])
    resp = client.patch(
        f"/api/kb/{kb['id']}",
        json={"name": unique("改名库"), "description": "新描述"},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    assert resp.json()["name"] != kb["name"]
    assert resp.json()["description"] == "新描述"


def test_delete_kb_cascades(client, admin):
    kb = create_kb(client, admin["headers"])
    resp = client.delete(f"/api/kb/{kb['id']}", headers=admin["headers"])
    assert resp.status_code == 204
    assert client.get(f"/api/kb/{kb['id']}", headers=admin["headers"]).status_code == 404


def test_member_has_no_access_by_default(client, admin):
    kb = create_kb(client, admin["headers"])
    member = register_user(client)
    resp = client.get(f"/api/kb/{kb['id']}", headers=member["headers"])
    assert resp.status_code == 403
    assert resp.json()["code"] == "40302"


def test_admin_sees_all_kbs(client, admin):
    kb = create_kb(client, admin["headers"])
    # 普通用户看不到 admin 的库，admin 看得到
    member = register_user(client)
    resp = client.get(f"/api/kb/{kb['id']}", headers=member["headers"])
    assert resp.status_code == 403
    resp = client.get(f"/api/kb/{kb['id']}", headers=admin["headers"])
    assert resp.status_code == 200
    assert resp.json()["my_role"] == "owner"


def test_member_roles_viewer_editor(client, admin):
    kb = create_kb(client, admin["headers"])
    member = register_user(client)
    # owner 添加 viewer
    resp = client.put(
        f"/api/kb/{kb['id']}/members",
        json={"members": [{"user_id": member["user"]["id"], "role": "viewer"}]},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(item["user_id"] == member["user"]["id"] and item["role"] == "viewer" for item in items)

    # viewer 可读
    assert client.get(f"/api/kb/{kb['id']}", headers=member["headers"]).status_code == 200
    # viewer 不可上传/重建
    upload = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("a.txt", b"hello")},
        headers=member["headers"],
    )
    assert upload.status_code == 403

    # 升级为 editor → 可上传
    client.put(
        f"/api/kb/{kb['id']}/members",
        json={"members": [{"user_id": member["user"]["id"], "role": "editor"}]},
        headers=admin["headers"],
    )
    upload = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("a.txt", "第一条 内容".encode())},
        headers=member["headers"],
    )
    assert upload.status_code == 201


def test_members_put_rejects_bad_role(client, admin):
    kb = create_kb(client, admin["headers"])
    member = register_user(client)
    resp = client.put(
        f"/api/kb/{kb['id']}/members",
        json={"members": [{"user_id": member["user"]["id"], "role": "owner"}]},
        headers=admin["headers"],
    )
    assert resp.status_code == 400


def test_members_put_ignores_owner_removal(client, admin):
    kb = create_kb(client, admin["headers"])
    resp = client.put(
        f"/api/kb/{kb['id']}/members",
        json={"members": [{"user_id": admin["user"]["id"], "role": "viewer"}]},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(item["user_id"] == admin["user"]["id"] and item["role"] == "owner" for item in items)


def test_non_admin_cannot_admin_endpoints(client, admin):
    member = register_user(client)
    resp = client.get("/api/admin/users", headers=member["headers"])
    assert resp.status_code == 403
    assert resp.json()["code"] == "40301"
    resp = client.get("/api/metrics", headers=member["headers"])
    assert resp.status_code == 403


def test_kb_not_found(client, admin):
    resp = client.get("/api/kb/999999", headers=admin["headers"])
    assert resp.status_code == 404
    assert resp.json()["code"] == "40401"


def test_members_list(client, admin):
    kb = create_kb(client, admin["headers"])
    member = register_user(client)
    client.put(
        f"/api/kb/{kb['id']}/members",
        json={"members": [{"user_id": member["user"]["id"], "role": "editor"}]},
        headers=admin["headers"],
    )
    resp = client.get(f"/api/kb/{kb['id']}/members", headers=admin["headers"])
    assert resp.status_code == 200
    roles = {item["user_id"]: item["role"] for item in resp.json()["items"]}
    assert roles[admin["user"]["id"]] == "owner"
    assert roles[member["user"]["id"]] == "editor"


def test_member_candidates_search(client, admin):
    """成员候选搜索（api.yaml /kb/{kb_id}/members/candidates）：owner/admin 专属，
    q 用户名子串/纯数字 id 匹配，脱敏分页 UserCandidatePage。"""
    kb = create_kb(client, admin["headers"])
    member = register_user(client)
    resp = client.get(
        f"/api/kb/{kb['id']}/members/candidates",
        params={"q": member["user"]["username"][:8]},
        headers=admin["headers"],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1
    assert data["page"] == 1
    assert data["page_size"] == 20
    assert any(item["id"] == member["user"]["id"] for item in data["items"])
    for item in data["items"]:
        assert set(item.keys()) == {"id", "username", "role", "is_active", "member_role"}
        assert "password" not in item and "email" not in item

    # 纯数字 q 按用户 id 精确匹配
    by_id = client.get(
        f"/api/kb/{kb['id']}/members/candidates",
        params={"q": str(member["user"]["id"])},
        headers=admin["headers"],
    )
    assert by_id.status_code == 200
    assert any(item["id"] == member["user"]["id"] for item in by_id.json()["items"])

    # 缺省 q 返回全部（分页）；member_role 反映现有成员关系（owner=owner、非成员=null）
    all_users = client.get(
        f"/api/kb/{kb['id']}/members/candidates",
        params={"page": 1, "page_size": 5},
        headers=admin["headers"],
    )
    assert all_users.status_code == 200
    data = all_users.json()
    assert data["total"] >= 2
    assert len(data["items"]) <= 5
    owner_item = client.get(
        f"/api/kb/{kb['id']}/members/candidates",
        params={"q": admin["user"]["username"]},
        headers=admin["headers"],
    ).json()["items"][0]
    assert owner_item["member_role"] == "owner"
    member_item = client.get(
        f"/api/kb/{kb['id']}/members/candidates",
        params={"q": member["user"]["username"]},
        headers=admin["headers"],
    ).json()["items"][0]
    assert member_item["member_role"] is None

    # 添加为 editor 后 member_role 变为 editor
    client.put(
        f"/api/kb/{kb['id']}/members",
        json={"members": [{"user_id": member["user"]["id"], "role": "editor"}]},
        headers=admin["headers"],
    )
    again = client.get(
        f"/api/kb/{kb['id']}/members/candidates",
        params={"q": member["user"]["username"][:8]},
        headers=admin["headers"],
    )
    assert again.json()["items"][0]["member_role"] == "editor"

    # 仅 owner/admin：普通成员无权（40302）
    other = register_user(client)
    denied = client.get(
        f"/api/kb/{kb['id']}/members/candidates", params={"q": "x"}, headers=other["headers"]
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "40302"
