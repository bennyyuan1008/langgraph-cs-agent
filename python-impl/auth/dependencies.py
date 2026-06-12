"""
FastAPI 依赖注入 — 从请求中提取认证用户信息
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from auth.jwt_handler import decode_access_token

_security = HTTPBearer(auto_error=False)


async def get_current_enterprise(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> dict:
    """
    FastAPI 依赖 — 从 JWT 提取当前企业+用户信息。

    要求请求携带 `Authorization: Bearer <token>` 头。
    返回 payload 字典：{enterprise_id, user_id, username, display_name, role, ...}
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少认证令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="令牌无效或已过期",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


async def optional_current_enterprise(
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
) -> dict | None:
    """
    可选的认证依赖 — 没有 token 时返回 None，不抛出 401。
    用于 /health 等公开端点。
    """
    if credentials is None:
        return None
    payload = decode_access_token(credentials.credentials)
    return payload
