"""Async Redis cache service with transparent sub-millisecond in-memory TTL fallback."""

from __future__ import annotations

import time
from typing import Any

import redis.asyncio as aioredis

from app.config import get_settings


class CacheService:
    """Caches serialized tr.query() payloads and match snapshots in Redis or memory."""

    def __init__(self) -> None:
        self._redis: aioredis.Redis | None = None
        self._redis_available: bool = False
        self._memory: dict[str, tuple[float, str]] = {}
        self._max_memory_items: int = 2048

    async def connect(self) -> None:
        settings = get_settings()
        try:
            client = aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            await client.ping()
            self._redis = client
            self._redis_available = True
        except Exception:
            self._redis = None
            self._redis_available = False

    async def close(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
        self._redis = None
        self._redis_available = False

    async def get(self, key: str) -> str | None:
        if self._redis_available and self._redis is not None:
            try:
                return await self._redis.get(key)
            except Exception:
                self._redis_available = False

        entry = self._memory.get(key)
        if entry is None:
            return None
        expires_at, payload = entry
        if expires_at < time.monotonic():
            self._memory.pop(key, None)
            return None
        return payload

    async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        ttl = ttl_seconds or get_settings().redis_cache_ttl_seconds
        if self._redis_available and self._redis is not None:
            try:
                await self._redis.setex(key, ttl, value)
                return
            except Exception:
                self._redis_available = False

        if len(self._memory) >= self._max_memory_items:
            # Evict oldest quarter
            for old_key in list(self._memory.keys())[: self._max_memory_items // 4]:
                self._memory.pop(old_key, None)
        self._memory[key] = (time.monotonic() + ttl, value)

    async def delete_prefix(self, prefix: str) -> None:
        if self._redis_available and self._redis is not None:
            try:
                keys = [k async for k in self._redis.scan_iter(match=f"{prefix}*")]
                if keys:
                    await self._redis.delete(*keys)
            except Exception:
                self._redis_available = False

        for k in [k for k in self._memory if k.startswith(prefix)]:
            self._memory.pop(k, None)

    def health_status(self) -> dict[str, Any]:
        return {
            "backend": "redis" if self._redis_available else "in_memory_fallback",
            "redis_connected": self._redis_available,
            "memory_entries": len(self._memory),
        }


cache_service = CacheService()
