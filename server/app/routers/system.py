"""系统路由（api.yaml system 组）：健康、指标、品牌、WebSocket 实时通道。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response, WebSocket, WebSocketDisconnect

from ..core.config import get_settings
from ..core.deps import require_admin
from ..core.errors import ApiError
from ..core.metrics import get_metrics
from ..core.security import verify_access
from ..core.ws import manager as ws_manager
from ..db.models import User
from ..db.session import SessionLocal
from ..services.admin.service import effective_settings

router = APIRouter(tags=["system"])

WS_AUTH_TIMEOUT = 10  # 连接后 10 秒内必须鉴权（WS-PROTOCOL §1）
WS_IDLE_TIMEOUT = 60  # 60 秒未收到任何消息即断开


@router.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": get_settings().version,
        "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


@router.get("/metrics")
def metrics(admin: User = Depends(require_admin)) -> Response:
    metrics_registry = get_metrics()
    extra = _dynamic_metrics()
    return Response(
        content=metrics_registry.render(extra=extra),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


def _dynamic_metrics() -> dict[str, str]:
    """进程/知识库动态指标（DATA-MODEL §5 清单）。"""
    lines: dict[str, str] = {}
    try:
        import psutil

        process = psutil.Process()
        memory = process.memory_info()
        lines["process_resident_memory_bytes"] = (
            f"# TYPE process_resident_memory_bytes gauge\n"
            f"process_resident_memory_bytes {memory.rss}"
        )
        lines["process_virtual_memory_bytes"] = (
            f"# TYPE process_virtual_memory_bytes gauge\n"
            f"process_virtual_memory_bytes {memory.vms}"
        )
    except Exception:  # noqa: BLE001 - psutil 缺失不影响服务
        lines["process_resident_memory_bytes"] = (
            "# TYPE process_resident_memory_bytes gauge\nprocess_resident_memory_bytes 0"
        )
    from sqlalchemy import func, select

    from ..core.paths import kb_dense_dir, kb_index_dir
    from ..db.models import Chunk, KnowledgeBase
    from ..services.ingestion.jobs import JobRunner

    lines.setdefault("kb_chunk_count", "# TYPE kb_chunk_count gauge")
    lines.setdefault("kb_index_size_bytes", "# TYPE kb_index_size_bytes gauge")
    lines.setdefault("kb_dense_size_bytes", "# TYPE kb_dense_size_bytes gauge")
    try:
        with SessionLocal() as session:
            kbs = session.scalars(select(KnowledgeBase)).all()
            for kb in kbs:
                count = int(
                    session.scalar(
                        select(func.count()).select_from(Chunk).where(Chunk.kb_id == kb.id)
                    )
                    or 0
                )
                lines["kb_chunk_count"] += f'\nkb_chunk_count{{kb_id="{kb.id}"}} {count}'
                lines["kb_index_size_bytes"] += (
                    f'\nkb_index_size_bytes{{kb_id="{kb.id}"}} {_dir_size(kb_index_dir(kb.id))}'
                )
                lines["kb_dense_size_bytes"] += (
                    f'\nkb_dense_size_bytes{{kb_id="{kb.id}"}} {_dir_size(kb_dense_dir(kb.id))}'
                )
    except Exception:  # noqa: BLE001
        pass
    runner = JobRunner.instance()
    lines["jobs_active"] = (
        "# TYPE jobs_active gauge\n"
        f"jobs_active {1 if _has_active_jobs() else 0}"
    )
    lines["jobs_queue_length"] = (
        "# TYPE jobs_queue_length gauge\n"
        f"jobs_queue_length {runner._queue.qsize()}"
    )
    lines["ws_connections_active"] = (
        "# TYPE ws_connections_active gauge\n"
        f"ws_connections_active {ws_manager.count()}"
    )
    return lines


def _has_active_jobs() -> bool:
    from ..db.repos import JobRepo

    try:
        with SessionLocal() as session:
            return JobRepo.active_count(session) > 0
    except Exception:  # noqa: BLE001
        return False


def _dir_size(directory) -> int:
    if not directory.exists():
        return 0
    total = 0
    for path in directory.glob("*"):
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:  # pragma: no cover
                pass
    return total


@router.get("/system/branding")
def branding() -> dict:
    """品牌信息（无鉴权，登录页使用）：name/logo_url/theme_color/favicon_url。"""
    settings = get_settings()
    effective = effective_settings()
    return {
        "name": effective.get("brand_name") or settings.brand_name,
        "logo_url": settings.brand_logo_url,
        "theme_color": settings.theme_color,
        "favicon_url": settings.favicon_url,
    }


# --------------------------------------------------------------------------- #
# WebSocket（WS-PROTOCOL.md）
# --------------------------------------------------------------------------- #

@router.websocket("/ws")
async def ws_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    user = await _ws_auth(websocket)
    if user is None:
        try:
            await websocket.close(code=4401)
        except Exception:  # noqa: BLE001
            pass
        return
    conn = await ws_manager.register(websocket, user.id, user.username, user.role)
    try:
        await websocket.send_json(
            {
                "type": "auth_ok",
                "data": {
                    "user_id": user.id,
                    "role": user.role,
                    "server_time": _server_time(),
                },
                "ts": _server_time(),
            }
        )
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=WS_IDLE_TIMEOUT)
            except TimeoutError:
                break
            except WebSocketDisconnect:
                break
            await _ws_handle(websocket, conn, user, message)
    finally:
        await ws_manager.unregister(conn)


async def _ws_auth(websocket: WebSocket) -> User | None:
    """查询参数 token 或 10 秒内首条 auth 消息；失败 close 4401/4403。"""
    token = websocket.query_params.get("token", "")
    if not token:
        try:
            first = await asyncio.wait_for(websocket.receive_json(), timeout=WS_AUTH_TIMEOUT)
        except (TimeoutError, WebSocketDisconnect):
            return None
        if not isinstance(first, dict) or first.get("type") != "auth":
            await _ws_send(websocket, "auth_fail", {"reason": "需要先发送 auth 消息"})
            return None
        data = first.get("data") or {}
        token = str(data.get("token", ""))
    try:
        payload = verify_access(token)
    except ApiError as exc:
        await _ws_send(websocket, "auth_fail", {"reason": exc.message})
        if exc.code == "40103":
            try:
                await websocket.close(code=4403)
            except Exception:  # noqa: BLE001
                pass
        return None
    with SessionLocal() as session:
        user = session.get(User, payload.user_id)
        if user is None:
            await _ws_send(websocket, "auth_fail", {"reason": "用户不存在"})
            return None
        if not user.is_active:
            await _ws_send(websocket, "auth_fail", {"reason": "账号已禁用"})
            try:
                await websocket.close(code=4403)
            except Exception:  # noqa: BLE001
                pass
            return None
        return user


async def _ws_handle(websocket: WebSocket, conn, user: User, message: dict) -> None:
    if not isinstance(message, dict):
        return
    msg_type = message.get("type", "")
    data = message.get("data") or {}
    if msg_type == "ping":
        conn.last_activity = __import__("time").monotonic()
        await websocket.send_json(
            {"type": "pong", "data": {"server_time": _server_time()}, "ts": _server_time()}
        )
        # 心跳复查用户状态（SECURITY.md §5）
        with SessionLocal() as session:
            row = session.get(User, user.id)
            if row is None or not row.is_active:
                await websocket.close(code=4403)
        return
    if msg_type == "subscribe":
        topics = data.get("topics") or []
        if isinstance(topics, list):
            for topic in topics:
                if _topic_allowed(user, topic):
                    conn.subscriptions.add(str(topic))
        return
    if msg_type == "unsubscribe":
        topics = data.get("topics") or []
        if isinstance(topics, list):
            for topic in topics:
                conn.subscriptions.discard(str(topic))
        return


def _topic_allowed(user: User, topic: str) -> bool:
    """订阅授权（WS-PROTOCOL §4）：无权限知识库静默忽略。"""
    if not topic.startswith("kb:"):
        return True
    try:
        kb_id = int(topic.split(":", 1)[1])
    except (ValueError, IndexError):
        return False
    from ..core.deps import kb_role
    from ..db.models import KnowledgeBase

    with SessionLocal() as session:
        kb = session.get(KnowledgeBase, kb_id)
        if kb is None:
            return False
        return bool(kb_role(session, kb, user))


async def _ws_send(websocket: WebSocket, event_type: str, data: dict) -> None:
    try:
        await websocket.send_json(
            {"type": event_type, "data": data, "ts": _server_time()}
        )
    except Exception:  # noqa: BLE001
        pass


def _server_time() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
