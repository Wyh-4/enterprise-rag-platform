"""管理端服务：统计、审计查询/导出、系统设置（密钥静态加密 + 回显打码）、任务列表。"""

from __future__ import annotations

import csv
import io
import os
import time
from datetime import UTC, datetime

from sqlalchemy import func, select

from ...core import security
from ...core.audit import audit
from ...core.config import get_settings
from ...core.errors import api_error
from ...core.ws import manager as ws_manager
from ...db.models import Chunk, Document, KnowledgeBase, Message
from ...db.repos import AuditRepo, JobRepo, SettingRepo, UserRepo
from ...db.session import SessionLocal

# 环境变量显式设置时优先于 DB 设置（SECURITY.md §9.3）
_RUNTIME_FIELDS = (
    "llm_base_url", "llm_model", "llm_api_key",
    "embedding_base_url", "embedding_model", "embedding_api_key",
    "registration_open", "max_upload_mb", "audit_retention_days", "brand_name",
)
_INT_FIELDS = {"max_upload_mb", "audit_retention_days"}
_BOOL_FIELDS = {"registration_open"}
_SECRET_FIELDS = {"llm_api_key", "embedding_api_key"}

# 字段 → 环境变量名（显式 env 检测的唯一依据；空字符串视为未设置）
_ENV_NAMES = {
    "llm_base_url": "LLM_BASE_URL",
    "llm_model": "LLM_MODEL",
    "llm_api_key": "LLM_API_KEY",
    "embedding_base_url": "EMBEDDING_BASE_URL",
    "embedding_model": "EMBEDDING_MODEL",
    "embedding_api_key": "EMBEDDING_API_KEY",
    "registration_open": "REGISTRATION_OPEN",
    "max_upload_mb": "MAX_UPLOAD_MB",
    "audit_retention_days": "AUDIT_RETENTION_DAYS",
    "brand_name": "BRAND_NAME",
}

_process_start = time.monotonic()


def _explicit_env_fields() -> set[str]:
    """真实环境变量中非空显式设置的字段（不能用 model_fields_set：
    pydantic-settings 会把含默认值的字段也计入 fields_set）。"""
    return {
        field
        for field, env_name in _ENV_NAMES.items()
        if os.environ.get(env_name, "").strip() != ""
    }


def effective_settings() -> dict:
    """运行时生效配置：环境变量 > DB 设置 > 默认值（config.get_settings）。

    注：显式环境变量判定基于 os.environ（非空）；.env 文件里的值只在
    DB 无覆盖时经 Settings 默认值生效（部署场景一律用真实环境变量注入）。
    """
    settings = get_settings()
    env_fields = _explicit_env_fields()
    with SessionLocal() as session:
        rows = SettingRepo.all(session)
    result: dict = {}
    for field in _RUNTIME_FIELDS:
        row = rows.get(field)
        if field in env_fields:
            result[field] = getattr(settings, field)
        elif row is not None and row.value:
            if row.is_secret:
                value = security.decrypt_secret(row.value)
                if not value:
                    continue  # 解密失败（密钥已轮换）→ 回落默认
            else:
                value = row.value
            result[field] = _coerce(field, value)
        else:
            result[field] = getattr(settings, field)
    return result


def _coerce(field: str, value: str):
    if field in _INT_FIELDS:
        try:
            return int(value)
        except (TypeError, ValueError):
            return getattr(get_settings(), field)
    if field in _BOOL_FIELDS:
        return str(value).lower() in {"1", "true", "yes", "on"}
    return str(value)


# --------------------------------------------------------------------------- #
# 统计（口径 DATA-MODEL §5）
# --------------------------------------------------------------------------- #

def stats() -> dict:
    with SessionLocal() as session:
        users_total = UserRepo.count(session)
        users_active = UserRepo.count_active(session)
        kb_total = int(session.scalar(select(func.count()).select_from(KnowledgeBase)) or 0)
        docs_total = int(session.scalar(select(func.count()).select_from(Document)) or 0)
        chunks_total = int(session.scalar(select(func.count()).select_from(Chunk)) or 0)
        chats_total = int(
            session.scalar(
                select(func.count()).select_from(Message).where(Message.role == "assistant")
            )
            or 0
        )
        jobs_pending = JobRepo.active_count(session)
        index_size = 0
        for kb in session.scalars(select(KnowledgeBase)).all():
            index_size += _dir_size_bytes(kb.id, "index") + _dir_size_bytes(kb.id, "dense")
    rss = _rss_bytes()
    return {
        "users_total": users_total,
        "users_active": users_active,
        "online_users": len(ws_manager.presence()),
        "kb_total": kb_total,
        "docs_total": docs_total,
        "chunks_total": chunks_total,
        "chats_total": chats_total,
        "index_size_bytes": index_size,
        "jobs_pending": jobs_pending,
        "server": {
            "rss_bytes": rss,
            "uptime_seconds": int(time.monotonic() - _process_start),
            "version": get_settings().version,
        },
    }


def _dir_size_bytes(kb_id: int, name: str) -> int:
    from ...core.paths import kb_dir

    directory = kb_dir(kb_id) / name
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


def _rss_bytes() -> int:
    try:
        import psutil

        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001
        return 0


# --------------------------------------------------------------------------- #
# 审计
# --------------------------------------------------------------------------- #

def audit_query(user_id: int | None, action: str | None, start: datetime | None,
                end: datetime | None, page: int, page_size: int) -> tuple[list[dict], int]:
    with SessionLocal() as session:
        rows, total = AuditRepo.query_page(session, user_id, action, start, end, page, page_size)
        items = [serialize_audit(row) for row in rows]
    return items, total


def serialize_audit(row) -> dict:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "username": row.username,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "ip": row.ip,
        "user_agent": row.user_agent,
        "detail_json": row.detail_json,
        "success": bool(row.success),
        "created_at": _iso(row.created_at),
    }


def audit_export(user_id: int, start: datetime | None, end: datetime | None) -> str:
    with SessionLocal() as session:
        rows = AuditRepo.export_rows(session, start, end)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "user_id", "username", "action", "resource_type", "resource_id",
                     "ip", "user_agent", "detail_json", "success", "created_at"])
    for row in rows:
        writer.writerow([row.id, row.user_id or "", row.username, row.action,
                         row.resource_type, row.resource_id, row.ip, row.user_agent,
                         row.detail_json, int(bool(row.success)), _iso(row.created_at)])
    audit("audit_exported", resource_type="audit",
          detail={"user_id": user_id, "rows": len(rows)})
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# 系统设置
# --------------------------------------------------------------------------- #

def get_settings_view() -> dict:
    effective = effective_settings()
    return {
        "llm_base_url": effective["llm_base_url"],
        "llm_model": effective["llm_model"],
        "llm_api_key_masked": security.mask_secret(effective["llm_api_key"]),
        "embedding_base_url": effective["embedding_base_url"],
        "embedding_model": effective["embedding_model"],
        "embedding_api_key_masked": security.mask_secret(effective["embedding_api_key"]),
        "registration_open": bool(effective["registration_open"]),
        "max_upload_mb": int(effective["max_upload_mb"]),
        "audit_retention_days": int(effective["audit_retention_days"]),
        "brand_name": effective["brand_name"],
        "updated_at": _iso(datetime.now(UTC).replace(tzinfo=None)),
    }


def update_settings(admin_id: int, payload: dict) -> dict:
    """密钥类明文入参 → 静态加密落库；变更键名记审计（不含值）。"""
    changed: list[str] = []
    with SessionLocal() as session:
        for field, value in payload.items():
            if field not in _RUNTIME_FIELDS or value is None:
                continue
            if field in _INT_FIELDS:
                if not 1 <= int(value) <= 5000:
                    raise api_error("40001", f"{field} 取值非法")
                stored = str(int(value))
            elif field in _BOOL_FIELDS:
                stored = "1" if bool(value) else "0"
            elif field in _SECRET_FIELDS:
                if str(value).strip():
                    stored = security.encrypt_secret(str(value).strip())
                else:
                    stored = ""  # 置空=清除，回落环境变量
            else:
                stored = str(value)[:2000]
            SettingRepo.put(session, field, stored, field in _SECRET_FIELDS, admin_id)
            changed.append(field)
        session.commit()
    if changed:
        audit(
            "settings_updated",
            resource_type="settings",
            detail={
                "keys": [
                    f"{field}_updated" if field in _SECRET_FIELDS else field
                    for field in changed
                ]
            },
        )
        _rebuild_runtime_clients()
    return get_settings_view()


def _rebuild_runtime_clients() -> None:
    """设置变更后重建 LLM/嵌入客户端。"""
    from ..chat.llm import reset_llm_client
    from ..indexing.embedder import reset_embedder

    reset_llm_client()
    reset_embedder()


# --------------------------------------------------------------------------- #
# 任务
# --------------------------------------------------------------------------- #

def list_jobs(kb_id: int | None, status: str | None, page: int, page_size: int) -> tuple[list[dict], int]:
    with SessionLocal() as session:
        rows, total = JobRepo.list_page(session, kb_id, status, page, page_size)
        items = [
            {
                "id": row.id,
                "kb_id": row.kb_id,
                "kind": row.kind,
                "target": row.target,
                "status": row.status,
                "progress": row.progress,
                "stage": row.stage,
                "error_message": row.error_message,
                "created_at": _iso(row.created_at),
                "finished_at": _iso(row.finished_at) if row.finished_at else None,
            }
            for row in rows
        ]
    return items, total


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")
