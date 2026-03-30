# ── Builder stage ──────────────────────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency spec first (layer cache optimization)
COPY pyproject.toml .

# Install all dependencies into a target directory
RUN pip install --upgrade pip && \
    pip install --no-cache-dir --prefix=/install \
    "fastapi>=0.115.0" \
    "uvicorn[standard]>=0.32.0" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.6.0" \
    "httpx>=0.27.0" \
    "anthropic>=0.40.0" \
    "openai>=1.54.0" \
    "redis[hiredis]>=5.2.0" \
    "sqlalchemy[asyncio]>=2.0.36" \
    "asyncpg>=0.30.0" \
    "alembic>=1.14.0" \
    "tiktoken>=0.8.0" \
    "opentelemetry-api>=1.28.0" \
    "opentelemetry-sdk>=1.28.0" \
    "opentelemetry-instrumentation-fastapi>=0.49b0" \
    "opentelemetry-instrumentation-httpx>=0.49b0" \
    "opentelemetry-exporter-otlp-proto-grpc>=1.28.0" \
    "prometheus-client>=0.21.0" \
    "structlog>=24.4.0" \
    "python-jose[cryptography]>=3.3.0" \
    "passlib[bcrypt]>=1.7.4" \
    "python-multipart>=0.0.12"

# ── Runtime stage ──────────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

LABEL maintainer="LLM Gateway Team"
LABEL description="Enterprise LLM Context & Routing Gateway"
LABEL version="1.0.0"

WORKDIR /app

# Runtime system deps (libpq for asyncpg)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Create non-root user
RUN groupadd --gid 1001 appgroup && \
    useradd --uid 1001 --gid appgroup --shell /bin/bash --create-home appuser

# Copy application source
COPY --chown=appuser:appgroup app/ /app/app/

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/v1/health || exit 1

# Default command — override workers in production
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
