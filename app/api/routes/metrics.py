"""GET /v1/metrics — in-process metrics snapshot."""
from __future__ import annotations

from fastapi import APIRouter

from app.models.response import MetricsSnapshot
from app.observability.metrics import get_metrics_store

router = APIRouter()


@router.get(
    "/metrics",
    response_model=MetricsSnapshot,
    summary="Current metrics snapshot",
    description=(
        "Returns in-process counters: total requests, cache hits, compression ratios, "
        "avg latency, cost estimates, and per-provider breakdown."
    ),
)
async def metrics() -> MetricsSnapshot:
    return get_metrics_store().snapshot()
