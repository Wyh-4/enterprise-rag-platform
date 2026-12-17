"""鉴权唯一入口：所有 router 通过依赖拿身份，业务代码不接受裸 token。"""

from __future__ import annotations

from fastapi import Depends, Path, Request
from sqlalchemy.orm import Session

from ..db.models import KBMember, KnowledgeBase, User
from ..db.session import get_db
from .errors import api_error
from .security import verify_access

_ROLE_RANK = {"viewer": 0, "editor": 1, "owner": 2}


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Bearer 解析 → 用户加载 → 启用校验（40101/40103）。"""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise api_error("40101")
    payload = verify_access(auth[7:].strip())
    user = db.get(User, payload.user_id)
    if user is None:
        raise api_error("40101")
    if not user.is_active:
        raise api_error("40103")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise api_error("40301")
    return user


def kb_role(db: Session, kb: KnowledgeBase, user: User) -> str:
    """当前用户在知识库的角色；admin 恒为 owner 等价。"""
    if user.role == "admin":
        return "owner"
    if kb.owner_id == user.id:
        return "owner"
    member = (
        db.query(KBMember)
        .filter(KBMember.kb_id == kb.id, KBMember.user_id == user.id)
        .first()
    )
    return member.role if member else ""


def require_kb_access(min_role: str = "viewer"):
    """依赖工厂：校验知识库存在性与当前用户角色（40302/40401），返回 (kb, role)。"""

    def dependency(
        kb_id: int = Path(..., description="知识库 id"),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> tuple[KnowledgeBase, str]:
        kb = db.get(KnowledgeBase, kb_id)
        if kb is None:
            raise api_error("40401")
        role = kb_role(db, kb, user)
        if not role or _ROLE_RANK.get(role, -1) < _ROLE_RANK.get(min_role, 0):
            raise api_error("40302")
        return kb, role

    return dependency
