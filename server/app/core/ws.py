"""WebSocket 连接池与订阅路由（WS-PROTOCOL.md）。

线程模型：业务线程（入库任务）通过 loop.call_soon_threadsafe 投递到连接自有
出站队列；每连接一个 writer 协程负责发送，队列满丢最旧并记指标（协议 §2.3）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi import WebSocket

from .metrics import get_metrics

logger = logging.getLogger(__name__)

OUTBOX_SIZE = 256  # 每连接出站队列上限
PROGRESS_PER_SECOND = 5  # job.progress 节流（协议 §3.2）


def _now_ts() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Connection:
    websocket: WebSocket
    user_id: int
    username: str = ""
    role: str = "member"
    subscriptions: set[str] = field(default_factory=set)
    outbox: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(OUTBOX_SIZE))
    loop: asyncio.AbstractEventLoop | None = None
    last_activity: float = field(default_factory=time.monotonic)
    last_progress_sent: float = 0.0
    _enqueued: int = 0

    @property
    def seq(self) -> int:
        """出站消息序号（进度节流用）。"""
        self._enqueued += 1
        return self._enqueued


class ConnectionManager:
    """连接池 + 事件路由；线程安全投递。"""

    def __init__(self) -> None:
        self._conns: dict[int, list[Connection]] = {}
        self._writer_tasks: dict[int, set[asyncio.Task]] = {}

    # ------------------------------------------------------------------ #
    async def register(self, websocket: WebSocket, user_id: int,
                       username: str, role: str) -> Connection:
        conn = Connection(
            websocket=websocket,
            user_id=user_id,
            username=username,
            role=role,
            loop=asyncio.get_running_loop(),
        )
        self._conns.setdefault(user_id, []).append(conn)
        task = asyncio.create_task(self._writer(conn))
        self._writer_tasks.setdefault(user_id, set()).add(task)
        get_metrics().set_gauge("ws_connections_active", self.count())
        if role == "admin":
            self.broadcast_admins(
                "presence", {"user_id": user_id, "username": username, "online": True}
            )
        return conn

    async def unregister(self, conn: Connection) -> None:
        conns = self._conns.get(conn.user_id)
        if conns and conn in conns:
            conns.remove(conn)
            if not conns:
                self._conns.pop(conn.user_id, None)
        get_metrics().set_gauge("ws_connections_active", self.count())
        if conn.role == "admin":
            self.broadcast_admins(
                "presence",
                {"user_id": conn.user_id, "username": conn.username, "online": False},
            )
        try:
            conn.outbox.put_nowait(None)  # 通知 writer 退出
        except asyncio.QueueFull:  # pragma: no cover
            pass

    async def _writer(self, conn: Connection) -> None:
        try:
            while True:
                item = await conn.outbox.get()
                if item is None:
                    break
                await conn.websocket.send_json(item)
        except Exception:  # noqa: BLE001 - 连接异常退出
            pass
        finally:
            await self.unregister(conn)

    # ------------------------------------------------------------------ #
    def _enqueue(self, conn: Connection, event_type: str, data: dict) -> None:
        if conn.loop is None or conn.loop.is_closed():
            return
        envelope = {"type": event_type, "data": data, "ts": _now_ts()}
        try:
            conn.loop.call_soon_threadsafe(self._put_nowait, conn, envelope)
        except RuntimeError:  # loop 已关闭
            pass

    def _put_nowait(self, conn: Connection, envelope: dict) -> None:
        try:
            conn.outbox.put_nowait(envelope)
        except asyncio.QueueFull:
            # 队列满：丢弃最旧（协议 §2.3）
            try:
                conn.outbox.get_nowait()
                conn.outbox.put_nowait(envelope)
            except (asyncio.QueueEmpty, asyncio.QueueFull):  # pragma: no cover
                pass
            get_metrics().inc("ws_drops_total")

    # ------------------------------------------------------------------ #
    def send_to_user(self, user_id: int, event_type: str, data: dict) -> None:
        for conn in list(self._conns.get(user_id, [])):
            if event_type == "job.progress":
                now = time.monotonic()
                if now - conn.last_progress_sent < 1.0 / PROGRESS_PER_SECOND:
                    continue  # 节流（协议 §3.2）
                conn.last_progress_sent = now
            self._enqueue(conn, event_type, data)

    def send_to_kb(self, kb_id: int, event_type: str, data: dict) -> None:
        """发给知识库全体成员（含 owner）与全部 admin（协议 §4 授权矩阵）。"""
        viewer_ids = self._kb_viewer_ids(kb_id)
        for user_id, conns in list(self._conns.items()):
            if user_id not in viewer_ids:
                continue
            for conn in conns:
                if event_type == "job.progress":
                    now = time.monotonic()
                    if now - conn.last_progress_sent < 1.0 / PROGRESS_PER_SECOND:
                        continue
                    conn.last_progress_sent = now
                self._enqueue(conn, event_type, data)

    def broadcast_admins(self, event_type: str, data: dict) -> None:
        for _user_id, conns in list(self._conns.items()):
            for conn in conns:
                if conn.role == "admin":
                    self._enqueue(conn, event_type, data)

    # ------------------------------------------------------------------ #
    @staticmethod
    def _kb_viewer_ids(kb_id: int) -> set[int]:
        """该知识库全体可见成员（viewer+editor+owner+admin）。"""
        try:
            from ..db.models import KBMember, KnowledgeBase, User
            from ..db.session import SessionLocal

            with SessionLocal() as session:
                kb = session.get(KnowledgeBase, kb_id)
                if kb is None:
                    return set()
                ids = {kb.owner_id}
                ids.update(
                    row.user_id
                    for row in session.query(KBMember.user_id).filter(KBMember.kb_id == kb_id)
                )
                ids.update(
                    row.id
                    for row in session.query(User.id).filter(User.role == "admin")
                )
                return ids
        except Exception:  # noqa: BLE001 - 事件投递失败不影响业务
            logger.exception("WS 知识库可见成员查询失败 kb=%s", kb_id)
            return set()

    def disconnect_user(self, user_id: int, code: int) -> None:
        """禁用/撤销时断开该用户全部连接（close code 4403）。"""
        for conn in list(self._conns.get(user_id, [])):
            if conn.loop is None or conn.loop.is_closed():
                continue

            async def _close(websocket: WebSocket = conn.websocket) -> None:
                try:
                    await websocket.close(code=code)
                except Exception:  # noqa: BLE001
                    pass

            try:
                conn.loop.call_soon_threadsafe(asyncio.ensure_future, _close())
            except RuntimeError:  # pragma: no cover
                pass

    def presence(self) -> list[dict]:
        """在线用户（admin 仪表用）。"""
        result = []
        for user_id, conns in self._conns.items():
            if conns:
                result.append({"user_id": user_id, "username": conns[0].username})
        return result

    def online_user_ids(self) -> set[int]:
        return set(self._conns.keys())

    def count(self) -> int:
        return sum(len(conns) for conns in self._conns.values())

    async def close_all(self, reason: str) -> None:
        """优雅停机预告 + 关闭全部连接。"""
        self.broadcast_admins("server.shutdown", {"reason": reason})
        for conns in list(self._conns.values()):
            for conn in conns:
                self._enqueue(conn, "server.shutdown", {"reason": reason})
        for user_id in list(self._conns.keys()):
            self.disconnect_user(user_id, 1001)


manager = ConnectionManager()
