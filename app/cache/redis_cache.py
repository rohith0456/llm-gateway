"""
Redis cache wrapper.
Supports:
- JSON get/set with TTL
- LLM response caching (keyed by model + stable_prefix hash)
- Rate limit counter (increment with expiry)
- Health check
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import redis.asyncio as aioredis

from app.config import Settings, get_settings
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

_cache_instance: "RedisCache | None" = None


class RedisCache:
    def __init__(self, client: aioredis.Redis, prefix: str, ttl: int) -> None:
        self._client = client
        self._prefix = prefix
        self._ttl = ttl

    @classmethod
    async def create(cls, settings: Settings) -> "RedisCache":
        client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=20,
        )
        return cls(
            client=client,
            prefix=settings.redis_prefix_cache,
            ttl=settings.cache_ttl_seconds,
        )

    def _make_key(self, key: str) -> str:
        return f"{self._prefix}{key}"

    def _hash_key(self, *parts: str) -> str:
        combined = "|".join(parts)
        return hashlib.sha256(combined.encode()).hexdigest()[:32]

    # ── Generic operations ────────────────────────────────────────────────────

    async def get(self, key: str) -> Any | None:
        try:
            raw = await self._client.get(self._make_key(key))
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.warning("cache_get_error", key=key, error=str(exc))
            return None

    async def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        try:
            serialized = json.dumps(value, default=str)
            await self._client.setex(
                self._make_key(key),
                ttl or self._ttl,
                serialized,
            )
            return True
        except Exception as exc:
            logger.warning("cache_set_error", key=key, error=str(exc))
            return False

    async def delete(self, key: str) -> bool:
        try:
            await self._client.delete(self._make_key(key))
            return True
        except Exception as exc:
            logger.warning("cache_delete_error", key=key, error=str(exc))
            return False

    # ── LLM response caching ──────────────────────────────────────────────────

    def llm_cache_key(
        self,
        provider: str,
        model: str,
        stable_prefix: str,
        dynamic_suffix: str,
        temperature: float,
    ) -> str:
        """
        Cache key for an LLM response.
        Keyed on provider+model+content+temperature.
        """
        return self._hash_key(provider, model, stable_prefix, dynamic_suffix, str(temperature))

    async def get_llm_response(
        self,
        provider: str,
        model: str,
        stable_prefix: str,
        dynamic_suffix: str,
        temperature: float,
    ) -> dict | None:
        key = self.llm_cache_key(provider, model, stable_prefix, dynamic_suffix, temperature)
        result = await self.get(f"llm:{key}")
        if result:
            logger.debug("cache_hit", provider=provider, model=model)
        return result

    async def set_llm_response(
        self,
        provider: str,
        model: str,
        stable_prefix: str,
        dynamic_suffix: str,
        temperature: float,
        response: dict,
        ttl: int | None = None,
    ) -> bool:
        key = self.llm_cache_key(provider, model, stable_prefix, dynamic_suffix, temperature)
        return await self.set(f"llm:{key}", response, ttl=ttl)

    # ── Rate limiting ─────────────────────────────────────────────────────────

    async def increment_with_expiry(self, key: str, ttl: int) -> int:
        """
        Increment counter at key. Set expiry if key is new.
        Used for sliding-window rate limiting.
        """
        full_key = self._make_key(key)
        try:
            pipe = self._client.pipeline()
            pipe.incr(full_key)
            pipe.expire(full_key, ttl)
            results = await pipe.execute()
            return results[0]
        except Exception as exc:
            logger.warning("rate_limit_counter_error", key=key, error=str(exc))
            return 0  # Fail open

    # ── Health ────────────────────────────────────────────────────────────────

    async def ping(self) -> bool:
        try:
            return await self._client.ping()
        except Exception:
            return False

    async def close(self) -> None:
        await self._client.aclose()


async def get_redis_cache(settings: Settings | None = None) -> RedisCache:
    """Return the application-level RedisCache singleton."""
    global _cache_instance
    if _cache_instance is None:
        s = settings or get_settings()
        _cache_instance = await RedisCache.create(s)
    return _cache_instance
