"""基于本地文件的登录会话存储。

设计：
1. 每次登录生成随机令牌（``secrets.token_urlsafe``），写入 ``.session/<token>.json``；
2. 文件内记录用户 ID、用户名、角色、创建时间与过期时间，不保存任何密码；
3. 启动时由 :func:`purge_invalid` 清理过期、损坏以及用户已删除/禁用的会话；
4. 所有文件按令牌白名单校验文件名，避免路径穿越；写入采用临时文件 + 原子替换。

浏览器端只需保存令牌（由 Gradio ``BrowserState`` 存入 localStorage），
服务重启后可凭令牌重新校验并恢复登录态。
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .config import PROJECT_ROOT, Settings

logger = logging.getLogger(__name__)

SESSION_DIR = PROJECT_ROOT / ".session"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60


class SessionError(RuntimeError):
    """会话存储相关错误。"""


@dataclass(frozen=True)
class Session:
    """一条已持久化的登录会话。"""

    token: str
    user_id: int
    username: str
    role: str
    created_at: float
    expires_at: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "user_id": self.user_id,
            "username": self.username,
            "role": self.role,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }


def ttl_seconds(settings: Settings | None = None) -> int:
    """会话有效期：优先取配置，兜底 7 天。"""
    if settings is not None:
        return max(60, int(settings.session_ttl_seconds))
    return DEFAULT_TTL_SECONDS


def _ensure_dir() -> None:
    SESSION_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)


def _is_valid_token(token: Any) -> bool:
    return isinstance(token, str) and bool(TOKEN_RE.match(token))


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:  # pragma: no cover - 磁盘权限异常
        logger.warning("删除会话文件失败 %s：%s", path, exc)


def create_session(user: dict[str, Any], ttl: int = DEFAULT_TTL_SECONDS) -> str:
    """为已通过密码校验的用户创建会话文件，返回令牌。"""
    _ensure_dir()
    now = time.time()
    token = secrets.token_urlsafe(32)
    session = Session(
        token=token,
        user_id=int(user["id"]),
        username=str(user.get("username", "")),
        role=str(user.get("role", "user")),
        created_at=now,
        expires_at=now + max(60, int(ttl)),
    )

    path = SESSION_DIR / f"{token}.json"
    tmp = SESSION_DIR / f".{token}.tmp"
    tmp.write_text(json.dumps(session.to_dict(), ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:  # pragma: no cover - Windows 权限位支持有限
        pass
    os.replace(tmp, path)
    logger.info("已创建登录会话：user=%s token=%s…", session.username, token[:8])
    return token


def load_session(token: Any) -> Session | None:
    """读取并校验会话；过期、损坏或令牌非法时返回 None 并清理文件。"""
    if not _is_valid_token(token):
        return None
    path = SESSION_DIR / f"{token}.json"
    if not path.is_file():
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _unlink(path)
        return None

    try:
        session = Session(
            token=str(data["token"]),
            user_id=int(data["user_id"]),
            username=str(data.get("username", "")),
            role=str(data.get("role", "user")),
            created_at=float(data.get("created_at", 0)),
            expires_at=float(data["expires_at"]),
        )
    except (KeyError, TypeError, ValueError):
        _unlink(path)
        return None

    if session.token != token or session.expires_at <= time.time():
        _unlink(path)
        return None
    return session


def delete_session(token: Any) -> bool:
    """删除指定令牌的会话文件。"""
    if not _is_valid_token(token):
        return False
    path = SESSION_DIR / f"{token}.json"
    if not path.is_file():
        return False
    _unlink(path)
    return True


def iter_sessions() -> Iterator[Session]:
    """遍历当前所有有效会话（顺带清理过期/损坏文件）。"""
    if not SESSION_DIR.is_dir():
        return
    for path in list(SESSION_DIR.glob("*.json")):
        session = load_session(path.stem)
        if session is not None:
            yield session


def delete_user_sessions(user_id: int, keep_token: str | None = None) -> int:
    """删除某个用户的全部会话，可保留当前设备令牌。"""
    removed = 0
    for session in list(iter_sessions()):
        if session.user_id != user_id:
            continue
        if keep_token and session.token == keep_token:
            continue
        if delete_session(session.token):
            removed += 1
    return removed


def purge_expired() -> int:
    """清理所有过期、损坏或命名非法的会话文件。"""
    if not SESSION_DIR.is_dir():
        return 0
    removed = 0
    for path in list(SESSION_DIR.glob("*")):
        if path.is_dir():
            continue
        token = path.stem
        if path.suffix != ".json" or not _is_valid_token(token):
            _unlink(path)
            removed += 1
            continue
        if load_session(token) is None:
            removed += 1
    return removed


def purge_invalid(settings: Settings) -> int:
    """启动时校验：清理过期会话，以及用户已删除/已禁用的会话。

    数据库暂时不可用时只做过期清理，不误删仍可能有效的会话。
    """
    from . import accounts

    removed = purge_expired()
    for session in list(iter_sessions()):
        try:
            user = accounts.get_user(settings, session.user_id)
        except Exception as exc:  # noqa: BLE001 - 启动阶段不应因单条查询中断
            logger.warning("校验会话 %s 时查询用户失败：%s", session.token[:8], exc)
            continue
        if user is None or not user["is_active"]:
            if delete_session(session.token):
                removed += 1
    if removed:
        logger.info("启动校验清理了 %d 个失效登录会话。", removed)
    return removed