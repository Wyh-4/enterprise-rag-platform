"""进程内滑动窗口限流（单实例无需 Redis；SECURITY.md §6）。"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING

from fastapi import Depends, Request

from ..db.session import get_db
from .config import get_settings
from .errors import ApiError, api_error

if TYPE_CHECKING:  # pragma: no cover
    from sqlalchemy.orm import Session

    from ..db.models import User

_Window = tuple[float, float]  # (limit, window_seconds)


class RateLimiter:
    """滑动窗口限流器；key → 命中时间戳队列，惰性清理。"""

    def __init__(self) -> None:
        self._buckets: dict[str, tuple[deque[float], float, float]] = {}
        self._last_purge = time.monotonic()

    def _purge(self) -> None:
        now = time.monotonic()
        if now - self._last_purge < 60:
            return
        stale = [
            key for key, (_, limit, window) in self._buckets.items()
            if now - window > limit  # 无法被任何窗口命中时清理（保守条件）
        ]
        for key in stale:
            self._buckets.pop(key, None)
        self._last_purge = now

    def check(self, key: str, limit: int, window: int) -> tuple[bool, int, int]:
        """返回 (允许?, 剩余次数, 重置秒数)。"""
        now = time.monotonic()
        self._purge()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = (deque(), float(limit), float(window))
            self._buckets[key] = bucket
        hits, _limit, _window = bucket
        while hits and now - hits[0] >= _window:
            hits.popleft()
        remaining = max(0, int(_limit) - len(hits))
        reset = 0 if not hits else max(1, int(_window - (now - hits[0])) + 1)
        if remaining == 0:
            return False, 0, reset
        hits.append(now)
        return True, remaining - 1, int(_window)


_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter()
    return _limiter


def rate_limit(
    key_fn: Callable[[Request], str],
    limit: int,
    window: int,
    scope: str = "general",
) -> Callable:
    """FastAPI 依赖工厂：拒绝时 429 + 42901，通过时写 X-RateLimit-* 头。"""

    def dependency(request: Request) -> None:
        key = f"{scope}:{key_fn(request)}"
        allowed, remaining, reset = get_limiter().check(key, limit, window)
        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(reset),
        }
        if not allowed:
            from .audit import audit
            from .metrics import get_metrics

            get_metrics().inc("rate_limit_rejections_total", {"scope": scope})
            audit(
                "rate_limited",
                resource_type="rate_limit",
                resource_id=scope,
                detail={"scope": scope, "limit": limit, "window": window},
                ip=_client_ip(request),
                success=False,
            )
            raise api_error("42901", headers=headers)
        request.state.rate_headers = headers

    return dependency


# 内置作用域规则表（SECURITY.md §6；粒度 分/时）
_SCOPE_RULES = {
    "login": ("rate_login", 60),
    "register": ("rate_register", 3600),
    "chat": ("rate_chat", 60),
    "upload": ("rate_upload", 3600),
}


def scoped_rate_limit(scope: str, by_user: bool = False) -> Callable:
    """按作用域读取配置限流：login/register 按 IP，chat/upload 按用户。"""

    def dependency(
        request: Request,
        db: Session = Depends(get_db),
        user: User | None = Depends(_optional_user),
    ) -> None:
        settings = get_settings()
        field, window = _SCOPE_RULES[scope]
        limit = int(getattr(settings, field))
        if by_user:
            if user is None:
                raise api_error("40101")
            key = f"{scope}:user:{user.id}"
        else:
            key = f"{scope}:ip:{_client_ip(request)}"
        allowed, remaining, reset = get_limiter().check(key, limit, window)
        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(reset),
        }
        if not allowed:
            from .audit import audit
            from .metrics import get_metrics

            get_metrics().inc("rate_limit_rejections_total", {"scope": scope})
            audit(
                "rate_limited",
                resource_type="rate_limit",
                resource_id=scope,
                detail={"scope": scope, "limit": limit, "window": window},
                ip=_client_ip(request),
                success=False,
            )
            raise api_error("42901", headers=headers)
        request.state.rate_headers = headers

    return dependency


def _optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """无/坏令牌时返回 None（限流键不要求鉴权成功的场景）。"""
    from .deps import get_current_user

    try:
        return get_current_user(request, db)
    except ApiError:
        return None


def _client_ip(request: Request) -> str:
    """IP 取 X-Forwarded-For 首段（仅信任 Caddy 注入，SECURITY.md §10）。"""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    return (request.client.host if request.client else "")[:45]
