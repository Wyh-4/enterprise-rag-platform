"""认证服务（SECURITY.md §3/§4）：注册自举、登录冷却、刷新轮换与重用检测。"""

from __future__ import annotations

import re
import threading
import time
from datetime import UTC, datetime

from ...core import security
from ...core.audit import audit
from ...core.config import get_settings
from ...core.errors import ApiError, api_error
from ...db.models import User
from ...db.repos import TokenRepo, UserRepo
from ...db.session import SessionLocal
from ..admin.service import effective_settings

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")
_LOGIN_ERROR = "用户名或口令错误"


def _login_error() -> ApiError:
    """登录失败恒返回同一信息（SECURITY.md §4：不区分账号是否存在）。"""
    return ApiError(401, "40101", _LOGIN_ERROR)

# 登录失败冷却：key=(username, ip) → (失败次数, 冷却截止时间戳)
_failures: dict[tuple[str, str], tuple[int, float]] = {}
_failures_lock = threading.Lock()


def _validate_credentials(username: str, password: str) -> None:
    if not _USERNAME_RE.match(username):
        raise api_error("40001", "用户名只能包含字母、数字、下划线（2~32 位）")
    if not 8 <= len(password) <= 128 or not password.strip():
        raise api_error("40001", "口令长度必须为 8~128 位且不能为纯空白")


def _check_cooldown(username: str, ip: str) -> None:
    settings = get_settings()
    key = (username.lower(), ip)
    with _failures_lock:
        entry = _failures.get(key)
        if entry is None:
            return
        failures, until = entry
        if failures >= settings.login_max_failures and time.monotonic() < until:
            raise api_error(
                "42901",
                f"失败次数过多，请 {settings.login_cooldown_minutes} 分钟后再试",
                headers={"Retry-After": str(max(1, int(until - time.monotonic())))},
            )
        if time.monotonic() >= until:
            _failures.pop(key, None)


def _record_failure(username: str, ip: str) -> None:
    settings = get_settings()
    key = (username.lower(), ip)
    with _failures_lock:
        failures, _until = _failures.get(key, (0, 0.0))
        _failures[key] = (failures + 1, time.monotonic() + settings.login_cooldown_minutes * 60)


def _clear_failures(username: str, ip: str) -> None:
    with _failures_lock:
        _failures.pop((username.lower(), ip), None)


# --------------------------------------------------------------------------- #
# 注册 / 登录
# --------------------------------------------------------------------------- #

def register(username: str, password: str, ip: str = "", ua: str = "") -> tuple[User, dict]:
    _validate_credentials(username, password)
    with SessionLocal() as session:
        if UserRepo.get_by_username(session, username) is not None:
            raise api_error("40901")
        users_total = UserRepo.count(session)
        is_first = users_total == 0
        if not is_first and not effective_settings().get("registration_open"):
            raise api_error("40303")
        user = UserRepo.create(
            session,
            username,
            security.hash_password(password),
            role="admin" if is_first else "member",
        )
        tokens = security.issue_tokens(session, user)
    audit("register", user=user, detail={"first_user": is_first}, ip=ip, ua=ua)
    return user, tokens


def login(username: str, password: str, ip: str = "", ua: str = "") -> tuple[User, dict]:
    username = (username or "").strip()
    _check_cooldown(username, ip)
    with SessionLocal() as session:
        user = UserRepo.get_by_username(session, username)
        if user is None:
            security.dummy_verify()  # 耗时均衡（SECURITY.md §4）
            _record_failure(username, ip)
            audit("login_failed", username=username, ip=ip, ua=ua,
                  detail={"reason": "user_not_found"}, success=False)
            raise _login_error()
        if not security.verify_password(password, user.password_hash):
            _record_failure(username, ip)
            audit("login_failed", user=user, ip=ip, ua=ua,
                  detail={"reason": "bad_password"}, success=False)
            raise _login_error()
        if not user.is_active:
            audit("login_failed", user=user, ip=ip, ua=ua,
                  detail={"reason": "disabled"}, success=False)
            raise api_error("40103", "账号已被禁用，请联系管理员")
        tokens = security.issue_tokens(session, user)
        user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
        session.commit()
    _clear_failures(username, ip)
    audit("login_success", user=user, ip=ip, ua=ua)
    return user, tokens


def device_login(username: str, password: str, device_id: str, device_name: str,
                 ip: str = "", ua: str = "") -> tuple[User, dict]:
    username = (username or "").strip()
    _check_cooldown(username, ip)
    with SessionLocal() as session:
        user = UserRepo.get_by_username(session, username)
        if user is None or not security.verify_password(password, user.password_hash or ""):
            security.dummy_verify()
            _record_failure(username, ip)
            audit("login_failed", username=username, ip=ip, ua=ua,
                  detail={"reason": "device_login_failed"}, success=False)
            raise _login_error()
        if not user.is_active:
            raise api_error("40103", "账号已被禁用，请联系管理员")
        # 同 device_id 重登：作废旧设备令牌（单设备单会话，SECURITY.md §3.2）
        from ...db.models import RefreshToken

        session.query(RefreshToken).filter(
            RefreshToken.user_id == user.id,
            RefreshToken.device_id == device_id,
            RefreshToken.kind == "device",
            RefreshToken.revoked_at.is_(None),
        ).update(
            {RefreshToken.revoked_at: datetime.now(UTC).replace(tzinfo=None)},
            synchronize_session=False,
        )
        tokens = security.issue_tokens(
            session, user, kind="device", device_id=device_id, device_name=device_name
        )
        user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
        session.commit()
    _clear_failures(username, ip)
    audit("device_login", user=user, ip=ip, ua=ua,
          detail={"device_id_tail": device_id[-8:] if device_id else "", "device_name": device_name[:64]})
    return user, tokens


# --------------------------------------------------------------------------- #
# 刷新 / 登出 / 设备管理 / 改密
# --------------------------------------------------------------------------- #

def refresh(refresh_token: str) -> dict:
    with SessionLocal() as session:
        tokens = security.rotate_refresh(session, refresh_token)
    audit("token_refresh")
    return tokens


def logout(refresh_token: str) -> None:
    from ...core.security import _token_hash
    from ...db.models import RefreshToken

    with SessionLocal() as session:
        row = (
            session.query(RefreshToken)
            .filter(RefreshToken.token_hash == _token_hash(refresh_token))
            .first()
        )
        user_id = row.user_id if row else None
        security.revoke_token(session, refresh_token)
    audit("logout", user=None, username="", resource_type="refresh_token",
          detail={"user_id": user_id}, success=True)


def change_password(user: User, old_password: str, new_password: str) -> None:
    if not 8 <= len(new_password) <= 128 or not new_password.strip():
        raise api_error("40001", "新口令长度必须为 8~128 位且不能为纯空白")
    if not security.verify_password(old_password, user.password_hash):
        raise ApiError(401, "40101", "旧口令错误")
    with SessionLocal() as session:
        row = UserRepo.get(session, user.id)
        if row is None:
            raise api_error("40101")
        row.password_hash = security.hash_password(new_password)
        session.commit()
        # 吊销全部刷新令牌（SECURITY.md §3.3；客户端 401 后重新登录）
        security.revoke_user_tokens(session, user.id)
    audit("password_changed", user=user)


def list_devices(user: User) -> list[dict]:
    with SessionLocal() as session:
        return TokenRepo.devices(session, user.id)


def revoke_device(user: User, device_id: str) -> bool:
    with SessionLocal() as session:
        revoked = TokenRepo.revoke_device_tokens(session, user.id, device_id)
    if revoked:
        audit("device_revoked", user=user, resource_type="device",
              resource_id=device_id[-8:])
    return revoked
