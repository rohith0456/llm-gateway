"""FastAPI application factory."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.middleware import ErrorNormalizationMiddleware, RequestIdMiddleware, TimingMiddleware
from app.api.routes import api_router
from app.config import get_settings
from app.observability.logging_config import configure_logging, get_logger
from app.observability.telemetry import instrument_fastapi, setup_telemetry

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup and shutdown lifecycle."""
    settings = get_settings()

    configure_logging(
        log_level=settings.log_level,
        json_logs=settings.is_production,
    )

    logger.info(
        "gateway_starting",
        version=settings.app_version,
        environment=settings.environment,
        debug=settings.debug,
    )

    # OpenTelemetry
    setup_telemetry(
        otlp_endpoint=settings.otlp_endpoint,
        enabled=settings.otlp_enabled,
        sample_rate=settings.trace_sample_rate,
    )

    # Create DB tables (dev/test only — use Alembic in production)
    if settings.environment == "development":
        try:
            from app.db.session import create_tables
            await create_tables()
            logger.info("db_tables_created")
        except Exception as exc:
            logger.warning("db_tables_create_failed", error=str(exc))

    # Warm up Redis
    try:
        from app.cache.redis_cache import get_redis_cache
        cache = await get_redis_cache(settings)
        ok = await cache.ping()
        logger.info("redis_status", connected=ok)
    except Exception as exc:
        logger.warning("redis_not_available", error=str(exc))

    logger.info("gateway_ready", host=settings.api_host, port=settings.api_port)

    yield

    logger.info("gateway_shutting_down")

    try:
        from app.cache.redis_cache import _cache_instance
        if _cache_instance:
            await _cache_instance.close()
    except Exception:
        pass

    from app.db.session import close_redis
    await close_redis()


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Enterprise LLM Context & Routing Gateway. "
            "Optimizes, compresses, routes, and audits every LLM request."
        ),
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        openapi_url="/openapi.json" if not settings.is_production else None,
        lifespan=lifespan,
    )

    # Middleware (outermost runs last)
    app.add_middleware(ErrorNormalizationMiddleware)
    app.add_middleware(TimingMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routes
    app.include_router(api_router, prefix=settings.api_prefix)

    @app.get("/", include_in_schema=False)
    async def root():
        return JSONResponse(
            {
                "service": settings.app_name,
                "version": settings.app_version,
                "docs": "/docs",
            }
        )

    instrument_fastapi(app)
    return app


app = create_app()
