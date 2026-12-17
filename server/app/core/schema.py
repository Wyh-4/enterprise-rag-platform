"""API 响应/请求模型：与 docs/api.yaml 的 components/schemas 一一对应。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Health(BaseModel):
    status: str = "ok"
    version: str = "1.0.0"
    time: str


class Branding(BaseModel):
    name: str = "企业知识库"
    logo_url: str = ""
    theme_color: str = "#0F62FE"
    favicon_url: str = ""


class UserOut(ORMModel):
    id: int
    username: str
    role: str
    is_active: bool
    created_at: datetime | None = None
    last_login_at: datetime | None = None

    @classmethod
    def from_user(cls, user) -> dict:
        return {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "is_active": bool(user.is_active),
            "created_at": iso(user.created_at),
            "last_login_at": iso(user.last_login_at),
        }


class RegisterRequest(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_]{2,32}$")
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str
    password: str


class DeviceLoginRequest(BaseModel):
    username: str
    password: str
    device_id: str
    device_name: str = Field(default="", max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8, max_length=128)


def auth_response(user: Any, tokens: dict, device_id: str | None = None) -> dict:
    body = {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": "bearer",
        "expires_in": tokens["expires_in"],
        "user": UserOut.from_user(user),
    }
    if device_id is not None:
        body["device_id"] = device_id
    return body


def device_info(item: dict) -> dict:
    return {
        "device_id": item.get("device_id", ""),
        "device_name": item.get("device_name", ""),
        "last_used_at": iso(item.get("last_used_at")),
        "created_at": iso(item.get("created_at")),
    }


class KBCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    chunk_size: int = Field(default=500, ge=100, le=2000)
    chunk_overlap: int = Field(default=75, ge=0, le=1000)


class KBUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class MembersUpdate(BaseModel):
    members: list[dict] = Field(default_factory=list)


def kb_out(kb: Any, my_role: str = "", chunk_count: int = 0) -> dict:
    return {
        "id": kb.id,
        "name": kb.name,
        "description": kb.description,
        "owner_id": kb.owner_id,
        "my_role": my_role,
        "chunk_size": kb.chunk_size,
        "chunk_overlap": kb.chunk_overlap,
        "index_status": kb.index_status,
        "chunk_count": chunk_count,
        "created_at": iso(kb.created_at),
        "updated_at": iso(kb.updated_at),
    }


def page_out(items: list, total: int, page: int, page_size: int) -> dict:
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def document_out(doc: Any) -> dict:
    return {
        "id": doc.id,
        "kb_id": doc.kb_id,
        "original_name": doc.original_name,
        "file_kind": doc.file_kind,
        "mime_type": doc.mime_type,
        "file_size": doc.file_size,
        "sha256": doc.sha256,
        "status": doc.status,
        "error_message": doc.error_message,
        "chunk_count": doc.chunk_count,
        "page_count": doc.page_count,
        "ocr_used": bool(doc.ocr_used),
        "created_by": doc.created_by,
        "created_at": iso(doc.created_at),
        "updated_at": iso(doc.updated_at),
    }


def job_out(job: Any) -> dict:
    return {
        "id": job.id,
        "kb_id": job.kb_id,
        "kind": job.kind,
        "target": job.target,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "error_message": job.error_message,
        "created_at": iso(job.created_at),
        "finished_at": iso(job.finished_at),
    }


def hit_out(hit: Any) -> dict:
    return {
        "chunk_id": hit.chunk_id,
        "doc_id": hit.doc_id,
        "doc_name": hit.doc_name,
        "heading_path": list(hit.heading_path),
        "page": hit.page,
        "content": hit.content[:500],
        "score": hit.score,
        "sparse_score": hit.sparse_score,
        "dense_score": hit.dense_score,
    }


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=50)
    doc_ids: list[int] | None = None
    rerank: bool = False


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    stream: bool = True
    top_k: int | None = Field(default=None, ge=1, le=50)
    rerank: bool = False


class ConversationCreate(BaseModel):
    kb_id: int
    title: str = Field(default="新会话", max_length=120)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


def conversation_out(conv: Any, message_count: int = 0) -> dict:
    return {
        "id": conv.id,
        "kb_id": conv.kb_id,
        "title": conv.title,
        "message_count": message_count,
        "created_at": iso(conv.created_at),
        "updated_at": iso(conv.updated_at),
    }


def message_out(message: Any, sources: list | None = None) -> dict:
    if sources is None:
        from ..services.chat.service import sources_from_json

        sources = sources_from_json(message.sources_json)
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "sources": sources,
        "created_at": iso(message.created_at),
    }


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_]{2,32}$")
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(pattern="^(admin|member)$")


class UserUpdate(BaseModel):
    role: str | None = Field(default=None, pattern="^(admin|member)$")
    is_active: bool | None = None


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class SettingsUpdate(BaseModel):
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    embedding_base_url: str | None = None
    embedding_model: str | None = None
    embedding_api_key: str | None = None
    registration_open: bool | None = None
    max_upload_mb: int | None = Field(default=None, ge=1, le=500)
    audit_retention_days: int | None = Field(default=None, ge=1, le=3650)
    brand_name: str | None = Field(default=None, max_length=100)
