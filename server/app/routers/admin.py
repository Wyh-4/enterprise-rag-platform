"""管理路由（api.yaml admin 组）：用户/统计/审计/设置/任务。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response

from ..core.deps import require_admin
from ..core.schema import (
    ResetPasswordRequest,
    SettingsUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
    page_out,
)
from ..db.models import User
from ..services.accounts import users as user_service
from ..services.admin import service as admin_service

router = APIRouter(prefix="/admin", tags=["admin"])


# --------------------------------------------------------------------------- #
# 用户
# --------------------------------------------------------------------------- #

@router.get("/users")
def list_users(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
               admin: User = Depends(require_admin)) -> dict:
    rows, total = user_service.list_users(page, page_size)
    return page_out([UserOut.from_user(row) for row in rows], total, page, page_size)


@router.post("/users", status_code=201)
def create_user(body: UserCreate, admin: User = Depends(require_admin)) -> dict:
    user = user_service.create_user(admin, body.username, body.password, body.role)
    return UserOut.from_user(user)


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, admin: User = Depends(require_admin)) -> dict:
    user = user_service.update_user(admin, user_id, body.role, body.is_active)
    return UserOut.from_user(user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, admin: User = Depends(require_admin)) -> Response:
    user_service.delete_user(admin, user_id)
    return Response(status_code=204)


@router.post("/users/{user_id}/reset-password", status_code=204)
def reset_password(user_id: int, body: ResetPasswordRequest,
                   admin: User = Depends(require_admin)) -> Response:
    user_service.reset_password(admin, user_id, body.new_password)
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# 统计 / 审计 / 设置 / 任务
# --------------------------------------------------------------------------- #

@router.get("/stats")
def stats(admin: User = Depends(require_admin)) -> dict:
    return admin_service.stats()


@router.get("/audit")
def audit_logs(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
               user_id: int | None = Query(default=None),
               action: str | None = Query(default=None),
               start: datetime | None = Query(default=None, alias="from"),
               end: datetime | None = Query(default=None, alias="to"),
               admin: User = Depends(require_admin)) -> dict:
    items, total = admin_service.audit_query(user_id, action, start, end, page, page_size)
    return page_out(items, total, page, page_size)


@router.get("/audit/export")
def audit_export(start: datetime | None = Query(default=None, alias="from"),
                 end: datetime | None = Query(default=None, alias="to"),
                 admin: User = Depends(require_admin)) -> Response:
    csv_text = admin_service.audit_export(admin.id, start, end)
    return Response(
        content="\ufeff" + csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=audit.csv"},
    )


@router.get("/settings")
def get_settings(admin: User = Depends(require_admin)) -> dict:
    return admin_service.get_settings_view()


@router.put("/settings")
def update_settings(body: SettingsUpdate, admin: User = Depends(require_admin)) -> dict:
    payload = {key: value for key, value in body.model_dump().items() if value is not None}
    return admin_service.update_settings(admin.id, payload)


@router.get("/jobs")
def list_jobs(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
              kb_id: int | None = Query(default=None),
              status: str | None = Query(default=None, pattern="^(pending|running|done|failed)$"),
              admin: User = Depends(require_admin)) -> dict:
    items, total = admin_service.list_jobs(kb_id, status, page, page_size)
    return page_out(items, total, page, page_size)
