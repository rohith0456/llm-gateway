"""In-process metrics store + Prometheus export."""
from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

from app.models.response import MetricsSnapshot


class MetricsStore:
    """Thread-safe in-memory metrics accumulator."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._total_requests = 0
        self._successful = 0
        self._failed = 0
        self._cache_hits = 0
        self._fallback_count = 0
        self._compression_ratios: list[float] = []
        self._latencies_ms: list[float] = []
        self._tokens_saved = 0
        self._total_cost = 0.0
        self._provider_counts: dict[str, int] = defaultdict(int)

    def record_request(
        self,
        success: bool,
        cache_hit: bool,
        fallback_used: bool,
        compression_ratio: float,
        latency_ms: float,
        tokens_saved: int,
        cost_usd: float,
        provider: str,
    ) -> None:
        with self._lock:
            self._total_requests += 1
            if success:
                self._successful += 1
            else:
                self._failed += 1
            if cache_hit:
                self._cache_hits += 1
            if fallback_used:
                self._fallback_count += 1
            self._compression_ratios.append(compression_ratio)
            self._latencies_ms.append(latency_ms)
            self._tokens_saved += tokens_saved
            self._total_cost += cost_usd
            self._provider_counts[provider] += 1

    def snapshot(self) -> MetricsSnapshot:
        with self._lock:
            avg_ratio = (
                sum(self._compression_ratios) / len(self._compression_ratios)
                if self._compression_ratios else 0.0
            )
            avg_lat = (
                sum(self._latencies_ms) / len(self._latencies_ms)
                if self._latencies_ms else 0.0
            )
            return MetricsSnapshot(
                total_requests=self._total_requests,
                successful_requests=self._successful,
                failed_requests=self._failed,
                cache_hits=self._cache_hits,
                fallback_count=self._fallback_count,
                avg_compression_ratio=round(avg_ratio, 4),
                avg_latency_ms=round(avg_lat, 2),
                total_tokens_saved=self._tokens_saved,
                total_cost_usd=round(self._total_cost, 6),
                provider_breakdown=dict(self._provider_counts),
            )


# Module-level singleton
_store = MetricsStore()


def get_metrics_store() -> MetricsStore:
    return _store
