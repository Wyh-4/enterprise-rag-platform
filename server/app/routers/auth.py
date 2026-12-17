"""认证路由（api.yaml auth 组）：注册/登录/刷新/登出/设备令牌/改密。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from ..core.deps import get_current_user
from ..core.limits import _client_ip, scoped_rate_limit
from ..core.schema import (
    ChangePasswordRequest,
    DeviceLoginRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    UserOut,
    auth_response,
    device_info,
)
from ..db.models import User
from ..services.accounts import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201,
             dependencies=[Depends(scoped_rate_limit("register"))])
def register(body: RegisterRequest, request: Request) -> dict:
    user, tokens = auth_service.register(body.username, body.password,
                                         ip=_client_ip(request), ua=_request_ua(request))
    return auth_response(user, tokens)


@router.post("/login", dependencies=[Depends(scoped_rate_limit("login"))])
def login(body: LoginRequest, request: Request) -> dict:
    user, tokens = auth_service.login(body.username, body.password,
                                      ip=_client_ip(request), ua=_request_ua(request))
    return auth_response(user, tokens)


@router.post("/refresh")
def refresh(body: RefreshRequest) -> dict:
    tokens = auth_service.refresh(body.refresh_token)
    user_data = tokens.get("user") or {}
    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": "bearer",
        "expires_in": tokens["expires_in"],
        "user": {
            "id": user_data.get("id"),
            "username": user_data.get("username", ""),
            "role": user_data.get("role", "member"),
            "is_active": bool(user_data.get("is_active", True)),
            "created_at": user_data.get("created_at"),
            "last_login_at": user_data.get("last_login_at"),
        },
    }


@router.post("/logout", status_code=204)
def logout(body: LogoutRequest) -> Response:
    auth_service.logout(body.refresh_token)
    return Response(status_code=204)


@router.post("/device-login")
def device_login(body: DeviceLoginRequest, request: Request) -> dict:
    user, tokens = auth_service.device_login(
        body.username, body.password, body.device_id, body.device_name,
        ip=_client_ip(request), ua=_request_ua(request),
    )
    return auth_response(user, tokens, device_id=body.device_id)


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return UserOut.from_user(user)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordRequest,
                    user: User = Depends(get_current_user)) -> Response:
    auth_service.change_password(user, body.old_password, body.new_password)
    return Response(status_code=204)


@router.get("/devices")
def devices(user: User = Depends(get_current_user)) -> dict:
    items = [device_info(item) for item in auth_service.list_devices(user)]
    return {"items": items}


@router.delete("/devices/{device_id}", status_code=204)
def revoke_device(device_id: str, user: User = Depends(get_current_user)) -> Response:
    from ..core.errors import api_error

    if not auth_service.revoke_device(user, device_id):
        raise api_error("40401", "设备不存在")
    return Response(status_code=204)


def _request_ua(request: Request) -> str:
    return request.headers.get("user-agent", "")[:255]
