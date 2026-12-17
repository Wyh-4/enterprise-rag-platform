"""用户管理服务（admin 专用）。"""

from __future__ import annotations

from ...core import security
from ...core.audit import audit
from ...core.errors import api_error
from ...core.ws import manager as ws_manager
from ...db.models import User
from ...db.repos import UserRepo
from ...db.session import SessionLocal


def create_user(admin: User, username: str, password: str, role: str) -> User:
    if not 8 <= len(password) <= 128 or not password.strip():
        raise api_error("40001", "口令长度必须为 8~128 位且不能为纯空白")
    with SessionLocal() as session:
        if UserRepo.get_by_username(session, username) is not None:
            raise api_error("40901")
        user = UserRepo.create(session, username, security.hash_password(password), role=role)
    audit("user_created", user=admin, resource_type="user", resource_id=str(user.id),
          detail={"username": username, "role": role})
    return user


def list_users(page: int, page_size: int) -> tuple[list[User], int]:
    with SessionLocal() as session:
        return UserRepo.list_page(session, page, page_size)


def update_user(admin: User, target_id: int, role: str | None,
                is_active: bool | None) -> User:
    with SessionLocal() as session:
        target = UserRepo.get(session, target_id)
        if target is None:
            raise api_error("40401", "用户不存在")
        changed: list[str] = []
        if role is not None and role != target.role:
            if target.id == admin.id:
                raise api_error("40301", "不能修改自己的角色")
            target.role = role
            changed.append(f"role={role}")
        if is_active is not None and is_active != target.is_active:
            if target.id == admin.id:
                raise api_error("40301", "不能禁用自己")
            target.is_active = is_active
            changed.append(f"is_active={is_active}")
        session.commit()
        if not is_active and is_active is not None:
            security.revoke_user_tokens(session, target.id)
            ws_manager.disconnect_user(target.id, 4403)
        elif changed:
            session.commit()
    audit("user_updated" if is_active is None or is_active else "user_activated",
          user=admin, resource_type="user", resource_id=str(target.id),
          detail={"changes": changed})
    return target


def reset_password(admin: User, target_id: int, new_password: str) -> None:
    if not 8 <= len(new_password) <= 128 or not new_password.strip():
        raise api_error("40001", "口令长度必须为 8~128 位且不能为纯空白")
    with SessionLocal() as session:
        target = UserRepo.get(session, target_id)
        if target is None:
            raise api_error("40401", "用户不存在")
        target.password_hash = security.hash_password(new_password)
        session.commit()
        security.revoke_user_tokens(session, target.id)
        ws_manager.disconnect_user(target.id, 4403)
    audit("user_updated", user=admin, resource_type="user", resource_id=str(target_id),
          detail={"changes": ["password_reset"]})


def delete_user(admin: User, target_id: int) -> None:
    with SessionLocal() as session:
        target = UserRepo.get(session, target_id)
        if target is None:
            raise api_error("40401", "用户不存在")
        if target.id == admin.id:
            raise api_error("40301", "不能删除自己")
        if target.role == "admin" and UserRepo.count_admins(session) <= 1:
            raise api_error("40301", "不能删除最后一名管理员")
        ws_manager.disconnect_user(target.id, 4403)
        UserRepo.delete(session, target)
    audit("user_deleted", user=admin, resource_type="user", resource_id=str(target_id),
          detail={"username": target.username})
