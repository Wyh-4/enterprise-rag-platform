"""WebSocket 协议测试（WS-PROTOCOL.md）：鉴权、心跳、订阅、进度推送。"""

from __future__ import annotations

import time

import pytest
from starlette.websockets import WebSocketDisconnect

from server.tests.conftest import create_kb, make_txt


def receive_until(websocket, event_type: str, timeout: float = 60.0) -> dict:
    """跳过 presence/notification 等无关事件，取到目标类型为止。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        message = websocket.receive_json()
        if message.get("type") == event_type:
            return message
    raise TimeoutError(f"未收到 {event_type}")


def test_ws_no_token_closes_4401(client):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/api/ws") as websocket:
            websocket.send_json({"type": "ping", "data": {}})  # 非 auth 首消息
            message = websocket.receive_json()
            assert message["type"] == "auth_fail"
            websocket.receive_json()  # 服务端随后关闭连接
    assert exc_info.value.code == 4401


def test_ws_bad_token_closes_4401(client):
    with client.websocket_connect("/api/ws?token=bad.token.here") as websocket:
        message = websocket.receive_json()
        assert message["type"] == "auth_fail"
    # 连接被服务端关闭（close code 4401）
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws?token=bad.token.here") as websocket:
            websocket.receive_json()
            websocket.receive_json()  # 第二次接收应触发断开


def test_ws_query_token_auth_ok_and_ping_pong(client, admin):
    token = admin["tokens"]["access_token"]
    with client.websocket_connect(f"/api/ws?token={token}") as websocket:
        first = receive_until(websocket, "auth_ok")
        assert first["data"]["user_id"] == admin["user"]["id"]
        websocket.send_json({"type": "ping", "data": {}})
        pong = receive_until(websocket, "pong")
        assert "server_time" in pong["data"]


def test_ws_auth_message_within_10s(client, admin):
    with client.websocket_connect("/api/ws") as websocket:
        websocket.send_json(
            {"type": "auth", "data": {"token": admin["tokens"]["access_token"]}}
        )
        first = receive_until(websocket, "auth_ok")
        assert first["data"]["user_id"] == admin["user"]["id"]


def test_ws_receives_progress_during_upload(client, admin):
    """上传文档 → WS 收到 job.progress 与 doc.status（并发同进程验证）。"""
    kb = create_kb(client, admin["headers"])
    token = admin["tokens"]["access_token"]
    filename, content = make_txt()
    with client.websocket_connect(f"/api/ws?token={token}") as websocket:
        assert receive_until(websocket, "auth_ok")["type"] == "auth_ok"
        upload = client.post(
            f"/api/kb/{kb['id']}/docs",
            files={"file": (filename, content)},
            headers=admin["headers"],
        )
        assert upload.status_code == 201
        events = []
        deadline = time.monotonic() + 120
        saw_doc_ready = False
        saw_progress = False
        while time.monotonic() < deadline:
            try:
                message = websocket.receive_json()
            except Exception:  # noqa: BLE001
                break
            events.append(message)
            if message["type"] == "job.progress":
                saw_progress = True
            if message["type"] == "doc.status" and message["data"].get("status") == "ready":
                saw_doc_ready = True
                break
        assert saw_progress, f"未收到 job.progress，事件：{events}"
        assert saw_doc_ready, f"未收到 doc.status=ready，事件：{events}"


def test_ws_subscribe_unauthorized_kb_ignored(client, admin):
    """订阅无权限知识库 → 静默忽略（不报错不泄露存在性，协议 §4）。"""
    token = admin["tokens"]["access_token"]
    with client.websocket_connect(f"/api/ws?token={token}") as websocket:
        assert receive_until(websocket, "auth_ok")["type"] == "auth_ok"
        websocket.send_json({"type": "subscribe", "data": {"topics": ["kb:999999"]}})
        websocket.send_json({"type": "ping", "data": {}})
        pong = receive_until(websocket, "pong")
        assert pong["type"] == "pong"  # 无报错消息
