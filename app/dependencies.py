"""
FastAPI dependency injection providers.
"""

from __future__ import annotations

from functools import lru_cache
from typing import AsyncGenerator

import redis.asyncio as aioredis
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache.redis_cache import RedisCache
from app.config import Settings, get_settings
from app.db.session import AsyncSessionFactory
from app.observability.logging_config import get_logger

logger = get_logger(__name__)
_bearer = HTTPBearer(auto_error=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_redis(
    settings: Settings = Depends(get_settings),
) -> RedisCache:
    """Return the application-level RedisCache singleton."""
    from app.cache.redis_cache import get_redis_cache
    return await get_redis_cache(settings)


async def get_tenant_id(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> str:
    """
    Extract tenant_id from JWT when auth is enabled.
    Falls back to 'default' in development.
    """
    if not settings.auth_enabled:
        # Allow explicit tenant override via header in dev
        return request.headers.get("X-Tenant-Id", "default")

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
        )
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        tenant_id: str = payload.get("tenant_id", "default")
        return tenant_id
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid authentication token: {exc}",
        ) from exc


async def verify_rate_limit(
    request: Request,
    tenant_id: str = Depends(get_tenant_id),
    redis: RedisCache = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> None:
    """Sliding-window rate limiter per tenant (requests per minute)."""
    if not settings.rate_limit_enabled:
        return

    key = f"{settings.redis_prefix_ratelimit}{tenant_id}:rpm"
    count = await redis.increment_with_expiry(key, ttl=60)
    if count > settings.rate_limit_requests_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded: {settings.rate_limit_requests_per_minute} requests/min",
            headers={"Retry-After": "60"},
        )
