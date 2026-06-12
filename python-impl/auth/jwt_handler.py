"""
JWT 令牌签发与验证
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

logger = logging.getLogger(__name__)

_ALGORITHM = "HS256"


def _get_secret() -> str:
    """从环境变量读取 JWT_SECRET，未配置则随机生成并警告"""
    secret = os.getenv("JWT_SECRET")
    if not secret:
        import secrets
        secret = secrets.token_hex(32)
        logger.warning(
            "JWT_SECRET 未设置，已生成随机密钥。生产环境请在 .env 中配置 JWT_SECRET。"
        )
    return secret


def _get_expiry_hours() -> int:
    try:
        return int(os.getenv("JWT_EXPIRY_HOURS", "24"))
    except (ValueError, TypeError):
        return 24


def create_access_token(
    data: dict[str, Any],
    expires_delta: timedelta | None = None,
) -> str:
    """
    签发 JWT 访问令牌。

    Args:
        data: 需包含 enterprise_id, user_id, username, display_name, role
        expires_delta: 过期时间，默认 JWT_EXPIRY_HOURS 小时
    """
    secret = _get_secret()
    expire_hours = expires_delta or timedelta(hours=_get_expiry_hours())
    now = datetime.now(timezone.utc)

    payload = {
        **data,
        "sub": data.get("user_id", data.get("sub", "")),
        "iat": now,
        "exp": now + expire_hours,
    }

    return jwt.encode(payload, secret, algorithm=_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    """
    解码并验证 JWT 令牌。

    Returns:
        有效时返回 payload 字典，无效或过期返回 None
    """
    secret = _get_secret()
    try:
        payload = jwt.decode(token, secret, algorithms=[_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        logger.warning("JWT 已过期")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"JWT 无效: {e}")
        return None
