"""统一错误信封与错误码（api.yaml 错误码表唯一实现）。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

# code -> (http, message)（api.yaml 顶部错误码表）
ERROR_CODES: dict[str, tuple[int, str]] = {
    "40001": (400, "请求体校验失败"),
    "40101": (401, "缺少或非法令牌"),
    "40102": (401, "令牌过期"),
    "40103": (401, "令牌或设备已撤销"),
    "40301": (403, "权限不足"),
    "40302": (403, "对该知识库无此操作权限"),
    "40303": (403, "注册已关闭，请联系管理员创建账号"),
    "40401": (404, "资源不存在"),
    "40901": (409, "用户名已存在"),
    "40902": (409, "知识库名称冲突"),
    "40903": (409, "内容重复（同知识库已存在相同文件）"),
    "41301": (413, "文件超过大小上限"),
    "41501": (415, "文件类型不支持或魔数不符"),
    "42201": (422, "解析失败（内容损坏或无法提取文本）"),
    "42202": (422, "压缩炸弹防护触发"),
    "42301": (409, "知识库忙（已有重建任务进行中）"),
    "42901": (429, "触发限流"),
    "50201": (502, "LLM/嵌入服务调用失败"),
    "50301": (503, "知识库索引不可用（无文档或未就绪）"),
    "50001": (500, "服务器内部错误"),
}


class ApiError(Exception):
    """带业务错误码的异常；所有 router/service 统一抛出。"""

    def __init__(self, status: int, code: str, message: str, detail: str = "",
                 headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.detail = detail
        self.headers = headers or {}


def api_error(code: str, detail: str = "", headers: dict[str, str] | None = None) -> ApiError:
    """按错误码表构造异常（未知码回退 50001）。"""
    http, message = ERROR_CODES.get(code, (500, ERROR_CODES["50001"][1]))
    return ApiError(http, code, message, detail, headers)


def error_body(status: int, code: str, message: str, detail: str = "") -> dict[str, Any]:
    return {"code": code, "message": message, "detail": detail}


def register_error_handlers(app: FastAPI) -> None:
    """装配统一错误处理：ApiError / 请求体校验 / 兜底 500。"""

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content=error_body(exc.status, exc.code, exc.message, exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        detail = ""
        if errors:
            first = errors[0]
            loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
            detail = f"{loc}: {first.get('msg', '')}" if loc else str(first.get("msg", ""))
        return JSONResponse(status_code=400, content=error_body(400, "40001", ERROR_CODES["40001"][1], detail[:500]))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("未处理异常：%s", exc)
        return JSONResponse(status_code=500, content=error_body(500, "50001", ERROR_CODES["50001"][1], ""))
