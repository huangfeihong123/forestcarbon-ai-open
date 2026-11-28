"""FastAPI 鉴权守卫。

`auth_guard`：挂在 /projects/* 路由上。`settings.auth_enabled=false`（默认）→ 匿名放行（不破坏 demo/测试）；
=true → 必须带有效 JWT（Authorization: Bearer 或 SSE 用的 ?access_token=），否则 401。
返回 current user（dict）或匿名占位，供路由取 actor/tenant。
"""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Query

from app.auth.security import decode_token
from app.core.config import settings

_ANON = {"username": "anonymous", "tenant_id": "public", "role": "anon", "anonymous": True}
# 已播种的演示账号（历史令牌可能无 readonly 字段）——按用户名兜底判定为只读。
_DEMO_READONLY = {"doe"}


def _extract(authorization: str | None, access_token: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return access_token  # SSE：EventSource 无法设 header，走 query


def current_user(authorization: str | None = Header(default=None),
                 access_token: str | None = Query(default=None)) -> dict:
    """解析当前用户。auth 关时始终匿名；auth 开时无/坏令牌 → 401。"""
    if not settings.auth_enabled:
        tok = _extract(authorization, access_token)
        if tok:  # 开发期也解析（若带了合法令牌就带出真身份，便于 actor 留痕）
            payload = decode_token(tok, settings.auth_secret)
            if payload:
                return payload
        return dict(_ANON)
    tok = _extract(authorization, access_token)
    payload = decode_token(tok or "", settings.auth_secret)
    if not payload:
        raise HTTPException(status_code=401, detail="未认证或令牌无效/过期",
                            headers={"WWW-Authenticate": "Bearer"})
    return payload


auth_guard = current_user  # 语义别名，供 include_router(dependencies=[...]) 使用


def require_write(user: dict = Depends(current_user)) -> dict:
    """写操作守卫：演示（只读）账号禁止上传 / 新建 / 写入，返回 403。

    只读判定：令牌带 readonly=True，或用户名属已知演示账号（兜底历史令牌）。
    auth 关（测试/默认）时 current_user 返回匿名（非只读）→ 放行，不破坏既有测试/demo。
    读操作（内置 demo 数据集出报告等）不挂本守卫，演示账号照常可用。
    """
    uname = user.get("sub") or user.get("username")
    if user.get("readonly") or uname in _DEMO_READONLY:
        raise HTTPException(status_code=403,
                            detail="演示账号为只读：可浏览与运行内置示例，但不支持上传/新建/写入。请「申请正式账号」。")
    return user
