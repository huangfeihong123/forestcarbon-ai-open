"""鉴权路由：登录 / 当前用户 / 注册。始终开放（不挂 auth_guard），供获取令牌。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import store
from app.auth.guard import current_user
from app.auth.security import encode_token
from app.core.config import settings

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class RegisterRequest(BaseModel):
    username: str
    password: str
    name: str = ""
    tenant_id: str = "t_demo"
    tenant_name: str | None = None
    role: str = "verifier"


def _issue(user: dict) -> dict:
    claims = {"sub": user["username"], "name": user.get("name", user["username"]),
              "tenant_id": user.get("tenant_id", "t_demo"), "role": user.get("role", "verifier"),
              "readonly": bool(user.get("readonly", False))}
    token = encode_token(claims, settings.auth_secret, ttl_s=settings.auth_token_ttl_s)
    return {"token": token, "token_type": "bearer", "expires_in": settings.auth_token_ttl_s,
            "user": claims, "auth_enforced": settings.auth_enabled}


@router.post("/login")
def login(req: LoginRequest) -> dict:
    """校验凭证 → 签发 JWT。公开版不内置默认账号。"""
    user = store.authenticate(req.username, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或口令错误")
    return _issue(user)


@router.get("/me")
def me(user: dict = Depends(current_user)) -> dict:
    """当前令牌对应的用户（auth 关且未带令牌时返回匿名占位）。"""
    return {"user": user, "auth_enforced": settings.auth_enabled}


@router.post("/register")
def register(req: RegisterRequest) -> dict:
    """注册新用户（口令强度 ≥8）。用户名占用/口令过弱 → 400。"""
    try:
        user = store.create_user(req.username, req.password, name=req.name,
                                 tenant_id=req.tenant_id, tenant_name=req.tenant_name,
                                 role=req.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _issue(user)
