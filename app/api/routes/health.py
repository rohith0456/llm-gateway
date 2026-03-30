"""GET /v1/health — liveness and dependency health check."""
from __future__ import annotations

import time

from fastapi import APIRouter

from app.config import get_settings
from app.models.response import HealthResponse

router = APIRouter()
_start_time = time.time()


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    description="Returns liveness status, version info, and dependency connectivity.",
)
async def health() -> HealthResponse:
    settings = get_settings()
    checks: dict = {}

    # Redis check
    try:
        from app.db.session import get_redis
        r = await get_redis()
        await r.ping()
        checks["redis"] = "ok"
    except Exception as exc:
        checks["redis"] = f"error: {exc}"

    # DB check
    try:
        from sqlalchemy import text
        from app.db.session import _engine
        async with _engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc}"

    checks["uptime_seconds"] = round(time.time() - _start_time, 1)

    all_ok = all(v == "ok" for k, v in checks.items() if k != "uptime_seconds")
    return HealthResponse(
        status="healthy" if all_ok else "degraded",
        version=settings.app_version,
        environment=settings.environment,
        checks=checks,
    )
