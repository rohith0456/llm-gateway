"""
Audit logging.
Every request is written to PostgreSQL for compliance and traceability.
DB writes are fire-and-forget (asyncio.create_task) — never block response path.
"""

from __future__ import annotations

import asyncio
import traceback
from datetime import datetime, timezone
from uuid import UUID

from app.observability.logging_config import get_logger

logger = get_logger(__name__)


async def write_audit_log(
    request_id: UUID | str,
    tenant_id: str,
    task: str,
    source_type: str,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: float,
    cost_usd: float,
    fallback_used: bool,
    redacted_fields: list[str],
    warnings: list[str],
    confidence: float,
    compression_ratio: float,
    error: str | None = None,
) -> None:
    """
    Write audit record to PostgreSQL.
    Called as fire-and-forget via asyncio.create_task.
    """
    try:
        from app.db.repository import AuditRepository
        from app.db.session import AsyncSessionFactory

        async with AsyncSessionFactory() as session:
            repo = AuditRepository(session)
            await repo.create_audit_record(
                request_id=str(request_id),
                tenant_id=tenant_id,
                task=task,
                source_type=source_type,
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
                cost_usd=cost_usd,
                fallback_used=fallback_used,
                redacted_fields=redacted_fields,
                warnings=warnings,
                confidence=confidence,
                compression_ratio=compression_ratio,
                error=error,
                created_at=datetime.now(timezone.utc),
            )
            await session.commit()
    except Exception as exc:
        # Audit failures must never surface to caller
        logger.error(
            "audit_log_write_failed",
            request_id=str(request_id),
            error=str(exc),
            traceback=traceback.format_exc()[-500:],
        )


def schedule_audit_log(**kwargs) -> None:
    """
    Schedule audit log write as background task.
    Safe to call from sync or async context.
    """
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(write_audit_log(**kwargs))
        else:
            loop.run_until_complete(write_audit_log(**kwargs))
    except RuntimeError:
        # No event loop — log warning and skip
        logger.warning("audit_log_skipped_no_event_loop", request_id=str(kwargs.get("request_id")))
