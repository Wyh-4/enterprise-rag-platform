"""用户与刷新令牌仓库。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import RefreshToken, User


class UserRepo:
    @staticmethod
    def count(session: Session) -> int:
        return int(session.scalar(select(func.count()).select_from(User)) or 0)

    @staticmethod
    def get_by_username(session: Session, username: str) -> User | None:
        return session.scalar(select(User).where(User.username == username))

    @staticmethod
    def get(session: Session, user_id: int) -> User | None:
        return session.get(User, user_id)

    @staticmethod
    def create(session: Session, username: str, password_hash: str, role: str = "member",
               is_active: bool = True) -> User:
        user = User(
            username=username,
            password_hash=password_hash,
            role=role,
            is_active=is_active,
        )
        session.add(user)
        session.commit()
        return user

    @staticmethod
    def list_page(session: Session, page: int, page_size: int) -> tuple[list[User], int]:
        total = int(session.scalar(select(func.count()).select_from(User)) or 0)
        rows = (
            session.scalars(
                select(User).order_by(User.id.desc()).offset((page - 1) * page_size).limit(page_size)
            ).all()
        )
        return list(rows), total

    @staticmethod
    def count_active(session: Session) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(User).where(User.is_active.is_(True))
            )
            or 0
        )

    @staticmethod
    def count_admins(session: Session) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(User).where(User.role == "admin")
            )
            or 0
        )

    @staticmethod
    def delete(session: Session, user: User) -> None:
        session.delete(user)
        session.commit()


class TokenRepo:
    @staticmethod
    def devices(session: Session, user_id: int) -> list[dict]:
        rows = (
            session.execute(
                select(
                    RefreshToken.device_id,
                    RefreshToken.device_name,
                    RefreshToken.created_at,
                    RefreshToken.last_used_at,
                )
                .where(
                    RefreshToken.user_id == user_id,
                    RefreshToken.kind == "device",
                    RefreshToken.revoked_at.is_(None),
                )
                .order_by(RefreshToken.created_at.desc())
            ).all()
        )
        result = []
        seen: set[str] = set()
        for device_id, device_name, created, last_used in rows:
            if device_id in seen:
                continue
            seen.add(device_id)
            result.append(
                {
                    "device_id": device_id,
                    "device_name": device_name or "",
                    "created_at": created or datetime.min,
                    "last_used_at": last_used,
                }
            )
        return result

    @staticmethod
    def revoke_device_tokens(session: Session, user_id: int, device_id: str) -> bool:
        rows = (
            session.scalars(
                select(RefreshToken).where(
                    RefreshToken.user_id == user_id,
                    RefreshToken.device_id == device_id,
                    RefreshToken.kind == "device",
                    RefreshToken.revoked_at.is_(None),
                )
            ).all()
        )
        if not rows:
            return False
        for row in rows:
            row.revoked_at = datetime.now(UTC).replace(tzinfo=None)
        session.commit()
        return True
