"""FastAPI 装配：中间件顺序（安全头 → 限流 → 审计/指标 → CORS → 路由）、启动钩子。"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .core.audit import cleanup_old_audits
from .core.audit import shutdown as audit_shutdown
from .core.config import get_settings
from .core.errors import error_body, register_error_handlers
from .core.limits import get_limiter
from .core.metrics import get_metrics
from .core.security import ensure_secrets
from .core.ws import manager as ws_manager
from .db.session import init_engine, run_migrations

logger = logging.getLogger(__name__)

# 通用限流豁免路径（SECURITY.md §6「其余 API」之外）
_RATE_EXEMPT = {"/api/health", "/api/system/branding", "/api/ws", "/api/metrics"}


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from .services.ingestion.jobs import JobRunner, register_default_handlers

        ensure_secrets()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.kbs_dir.mkdir(parents=True, exist_ok=True)
        settings.tmp_dir.mkdir(parents=True, exist_ok=True)
        init_engine()
        run_migrations()
        register_default_handlers()
        runner = JobRunner.instance()
        runner.start()
        runner.recover()  # 恢复未完成任务（置 failed 可查）
        cleanup_old_audits()
        logger.info("服务启动完成：%s v%s", settings.brand_name, settings.version)
        yield
        runner.stop()
        try:
            await ws_manager.close_all("server_shutdown")
        except Exception:  # noqa: BLE001
            pass
        audit_shutdown()
        logger.info("服务已停止")

    app = FastAPI(
        title="企业知识库平台 API",
        description="企业级私有化多模态 RAG 知识库平台（契约：docs/api.yaml）",
        version=settings.version,
        docs_url="/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    register_error_handlers(app)

    # 中间件装配顺序（ARCHITECTURE §3.9）：安全响应头 → 限流 → 审计上下文 → CORS → 路由
    app.add_middleware(_AuditContextMiddleware)
    app.add_middleware(_RateLimitMiddleware)
    app.add_middleware(_SecurityHeadersMiddleware)
    # CORS：默认同源不挂载；仅 CORS_ORIGINS 白名单非空时启用（SECURITY.md §2.5，绝不默认 *）
    cors_origins = settings.cors_origin_list
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"],
        )

    from .routers import admin, auth, chat, docs, kb, system

    # 单应用 + /api 前缀：/docs 展示完整契约端点
    app.include_router(auth.router, prefix="/api")
    app.include_router(kb.router, prefix="/api")
    app.include_router(docs.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(admin.router, prefix="/api")
    app.include_router(system.router, prefix="/api")

    # 生产同源托管 web/dist（存在才挂载，避免本地开发误挂）
    static_dir = settings.static_dir
    if (static_dir / "index.html").is_file():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")

    return app


# --------------------------------------------------------------------------- #
# 中间件实现
# --------------------------------------------------------------------------- #

class _SecurityHeadersMiddleware:
    """每个响应注入安全头（SECURITY.md §2.4）与作用域限流头。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers", []))
                headers.setdefault(b"x-content-type-options", b"nosniff")
                headers.setdefault(b"x-frame-options", b"DENY")
                headers.setdefault(b"referrer-policy", b"strict-origin-when-cross-origin")
                headers.setdefault(
                    b"content-security-policy",
                    b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    b"img-src 'self' data:; connect-src 'self'",
                )
                if message["status"] not in (204, 304):
                    headers.setdefault(b"cache-control", b"no-store")
                # 作用域限流头（scoped_rate_limit 依赖写入 request.state）
                for key, value in getattr(request.state, "rate_headers", {}).items():
                    headers.setdefault(key.lower().encode(), str(value).encode())
                message["headers"] = list(headers.items())
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _RateLimitMiddleware:
    """其余 API 120 次/分/IP 通用限流（SECURITY.md §6）。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        path = request.url.path
        rate_headers: dict[bytes, bytes] = {}
        if path.startswith("/api") and path not in _RATE_EXEMPT and request.method != "OPTIONS":
            settings = get_settings()
            limiter = get_limiter()
            ip = _client_ip(request)
            allowed, remaining, reset = limiter.check(
                f"general:ip:{ip}", settings.rate_general, 60
            )
            rate_headers = {
                b"x-ratelimit-limit": str(settings.rate_general).encode(),
                b"x-ratelimit-remaining": str(remaining).encode(),
                b"x-ratelimit-reset": str(reset).encode(),
            }
            if not allowed:
                get_metrics().inc("rate_limit_rejections_total", {"scope": "general"})
                response = JSONResponse(
                    status_code=429,
                    content=error_body(429, "42901", "触发限流", ""),
                    headers={
                        "X-RateLimit-Limit": str(settings.rate_general),
                        "X-RateLimit-Remaining": "0",
                        "X-RateLimit-Reset": str(reset),
                    },
                )
                await response(scope, receive, send)
                return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers", []))
                for key, value in rate_headers.items():
                    headers.setdefault(key, value)
                message["headers"] = list(headers.items())
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _AuditContextMiddleware:
    """审计上下文（IP/UA 注入）+ HTTP 指标计数/时延。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        started = time.monotonic()
        request.state.ip = _client_ip(request)
        request.state.ua = request.headers.get("user-agent", "")[:255]

        status_holder = {"status": 500}

        async def send_with_metrics(message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
            await send(message)

        route = ""
        try:
            route = request.scope.get("route", None)
            route = getattr(route, "path", "") if route else ""
        except Exception:  # noqa: BLE001
            route = ""
        try:
            await self.app(scope, receive, send_with_metrics)
        finally:
            metrics = get_metrics()
            metrics.inc("http_requests_total", {"route": route or "unmatched",
                                                "status": str(status_holder["status"])})
            metrics.observe("http_request_duration_seconds", time.monotonic() - started)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    return (request.client.host if request.client else "")[:45]


app = create_app()
