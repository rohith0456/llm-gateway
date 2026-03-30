"""
Data access layer — audit records and metrics.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditRecord, MetricsSnapshot
from app.observability.logging_config import get_logger

logger = get_logger(__name__)


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_audit_record(
        self,
        request_id: str,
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
        error: str | None,
        created_at: datetime,
    ) -> AuditRecord:
        record = AuditRecord(
            request_id=request_id,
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
            confidence=confidence,
            compression_ratio=compression_ratio,
            error=error,
            redacted_fields=redacted_fields,
            warnings=warnings,
            created_at=created_at,
        )
        self._session.add(record)
        return record

    async def get_recent_records(
        self, tenant_id: str, limit: int = 100
    ) -> list[AuditRecord]:
        stmt = (
            select(AuditRecord)
            .where(AuditRecord.tenant_id == tenant_id)
            .order_by(AuditRecord.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_aggregate_metrics(
        self,
        tenant_id: str | None = None,
        since: datetime | None = None,
    ) -> dict[str, Any]:
        """Compute aggregate metrics from audit records."""
        stmt = select(
            func.count(AuditRecord.id).label("total_requests"),
            func.sum(AuditRecord.input_tokens).label("total_input_tokens"),
            func.sum(AuditRecord.output_tokens).label("total_output_tokens"),
            func.sum(AuditRecord.cost_usd).label("total_cost_usd"),
            func.avg(AuditRecord.latency_ms).label("avg_latency_ms"),
            func.avg(AuditRecord.compression_ratio).label("avg_compression_ratio"),
            func.sum(
                func.cast(AuditRecord.fallback_used, type_=type(0))
            ).label("fallback_count"),
        )
        if tenant_id:
            stmt = stmt.where(AuditRecord.tenant_id == tenant_id)
        if since:
            stmt = stmt.where(AuditRecord.created_at >= since)

        result = await self._session.execute(stmt)
        row = result.mappings().first()

        if not row:
            return {}

        return {
            "total_requests": row["total_requests"] or 0,
            "total_input_tokens": row["total_input_tokens"] or 0,
            "total_output_tokens": row["total_output_tokens"] or 0,
            "total_cost_usd": float(row["total_cost_usd"] or 0),
            "avg_latency_ms": float(row["avg_latency_ms"] or 0),
            "avg_compression_ratio": float(row["avg_compression_ratio"] or 0),
            "fallback_count": row["fallback_count"] or 0,
        }


class MetricsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_latest_snapshot(self) -> MetricsSnapshot | None:
        stmt = (
            select(MetricsSnapshot)
            .order_by(MetricsSnapshot.snapshot_at.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()
