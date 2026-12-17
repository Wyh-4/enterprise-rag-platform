"""审计日志：一处调用完成日志构造、限长截断、异步落库（失败不阻断业务）。"""

from __future__ import annotations

import json
import logging
import queue
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from .config import get_settings

logger = logging.getLogger(__name__)

MAX_DETAIL = 4096  # detail_json 上限（SECURITY.md §10）

_queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=10_000)
_stop = threading.Event()
_writer: threading.Thread | None = None


def audit(
    action: str,
    *,
    user: Any | None = None,
    username: str = "",
    resource_type: str = "",
    resource_id: str = "",
    detail: Any | None = None,
    ip: str = "",
    ua: str = "",
    success: bool = True,
) -> None:
    """异步落库一条审计日志。user 传 ORM 对象（取其 id/username）。"""
    if user is not None:
        user_id, snap = int(user.id), str(getattr(user, "username", ""))
    else:
        user_id, snap = None, username
    if detail is not None:
        try:
            text = json.dumps(detail, ensure_ascii=False, default=str)
        except (TypeError, ValueError):  # pragma: no cover
            text = str(detail)
        text = text[:MAX_DETAIL]
    else:
        text = ""
    record = {
        "user_id": user_id,
        "username": (snap or "")[:32],
        "action": action[:64],
        "resource_type": resource_type[:32],
        "resource_id": str(resource_id)[:64],
        "ip": ip[:45],
        "user_agent": ua[:255],
        "detail_json": text,
        "success": bool(success),
        "created_at": datetime.now(UTC).replace(tzinfo=None),
    }
    try:
        _queue.put_nowait(record)
    except queue.Full:
        logger.warning("审计队列已满，丢弃一条：%s", action)
    _ensure_writer()


def _ensure_writer() -> None:
    global _writer
    if _writer is not None and _writer.is_alive():
        return
    if _stop.is_set():
        return
    _writer = threading.Thread(target=_writer_loop, name="audit-writer", daemon=True)
    _writer.start()


def _writer_loop() -> None:
    """批量落库；数据库暂不可用时丢弃并记日志（不阻断业务）。"""
    from ..db.models import AuditLog
    from ..db.session import SessionLocal

    while not _stop.is_set():
        try:
            record = _queue.get(timeout=1.0)
        except queue.Empty:
            continue
        try:
            with SessionLocal() as session:
                session.add(AuditLog(**record))
                session.commit()
        except Exception:  # noqa: BLE001 - 审计失败只记服务日志
            logger.exception("审计日志落库失败：%s", record.get("action"))


def cleanup_old_audits() -> None:
    """按保留期清理（启动与后台周期执行，SECURITY.md §10）。"""
    try:
        from ..db.models import AuditLog
        from ..db.session import SessionLocal

        days = get_settings().audit_retention_days
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
        with SessionLocal() as session:
            session.query(AuditLog).filter(AuditLog.created_at < cutoff).delete(
                synchronize_session=False
            )
            session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("审计清理失败")


def flush() -> None:
    """优雅停机：等待队列清空（最多 5 秒）。"""
    deadline = datetime.now(UTC) + timedelta(seconds=5)
    while datetime.now(UTC) < deadline and not _queue.empty():
        threading.Event().wait(0.05)


def shutdown() -> None:
    _stop.set()
    if _writer is not None:
        _writer.join(timeout=5)
