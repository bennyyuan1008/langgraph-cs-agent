"""
短期记忆 — 基于Redis的会话级记忆
存储最近N轮对话上下文，设置TTL自动过期。
适合维护多轮对话的连续性。

多租户支持：Redis key 按 {enterprise_id}:{user_id}:{session_id} 隔离。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

try:
    import redis.asyncio as aioredis
except ImportError:
    aioredis = None


class ShortTermMemory:
    """
    短期记忆：基于Redis的会话缓存。

    特点：
    - Redis存储，支持分布式部署
    - TTL自动过期（默认30分钟）
    - 保留最近N轮对话
    - 支持滑动窗口淘汰
    - key 按 {enterprise_id}:{user_id}:{session_id} 三层隔离
    """

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        max_turns: int = 20,
        ttl_seconds: int = 1800,
    ):
        self.max_turns = max_turns
        self.ttl_seconds = ttl_seconds
        self._redis_url = redis_url
        self._redis: Any = None
        self._fallback_store: dict[str, list] = {}

    async def _get_redis(self):
        """懒加载Redis连接"""
        if self._redis is None:
            if aioredis is None:
                return None
            try:
                self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
                await self._redis.ping()
            except Exception:
                self._redis = None
        return self._redis

    def _session_key(self, enterprise_id: str, user_id: str, session_id: str) -> str:
        return f"smartcs:short_term:{enterprise_id}:{user_id}:{session_id}"

    def _fallback_key(self, enterprise_id: str, user_id: str, session_id: str) -> str:
        return f"{enterprise_id}:{user_id}:{session_id}"

    async def add_message(
        self, enterprise_id: str, user_id: str, session_id: str, role: str, content: str
    ) -> None:
        """添加一条对话消息"""
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat(),
        }

        r = await self._get_redis()

        if r is not None:
            key = self._session_key(enterprise_id, user_id, session_id)
            await r.rpush(key, json.dumps(message, ensure_ascii=False))
            await r.ltrim(key, -self.max_turns, -1)
            await r.expire(key, self.ttl_seconds)
        else:
            fkey = self._fallback_key(enterprise_id, user_id, session_id)
            if fkey not in self._fallback_store:
                self._fallback_store[fkey] = []
            self._fallback_store[fkey].append(message)
            if len(self._fallback_store[fkey]) > self.max_turns:
                self._fallback_store[fkey] = self._fallback_store[fkey][-self.max_turns:]

    async def get_history(
        self, enterprise_id: str, user_id: str, session_id: str, last_n: int | None = None
    ) -> list[dict]:
        """获取对话历史"""
        r = await self._get_redis()

        if r is not None:
            key = self._session_key(enterprise_id, user_id, session_id)
            n = last_n or self.max_turns
            raw = await r.lrange(key, -n, -1)
            return [json.loads(item) for item in raw]
        else:
            fkey = self._fallback_key(enterprise_id, user_id, session_id)
            history = self._fallback_store.get(fkey, [])
            if last_n:
                return history[-last_n:]
            return list(history)

    async def clear(self, enterprise_id: str, user_id: str, session_id: str) -> None:
        """清除指定会话的短期记忆"""
        r = await self._get_redis()
        if r is not None:
            await r.delete(self._session_key(enterprise_id, user_id, session_id))
        else:
            fkey = self._fallback_key(enterprise_id, user_id, session_id)
            self._fallback_store.pop(fkey, None)

    async def get_context_window(
        self, enterprise_id: str, user_id: str, session_id: str, max_tokens: int = 4000
    ) -> str:
        """获取适配上下文窗口大小的对话历史文本"""
        history = await self.get_history(enterprise_id, user_id, session_id)

        context_parts = []
        estimated_tokens = 0

        for msg in reversed(history):
            msg_text = f"{msg['role']}: {msg['content']}"
            msg_tokens = len(msg_text) // 2  # 粗略估算
            if estimated_tokens + msg_tokens > max_tokens:
                break
            context_parts.insert(0, msg_text)
            estimated_tokens += msg_tokens

        return "\n".join(context_parts)
