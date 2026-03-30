"""Outbound response models."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TokenMetrics(BaseModel):
    raw_tokens: int = 0
    optimized_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    compression_ratio: float = 0.0
    estimated_cost_usd: float = 0.0

    def compute_ratio(self) -> None:
        if self.raw_tokens > 0:
            ratio = 1.0 - (self.optimized_tokens / self.raw_tokens)
            self.compression_ratio = round(max(0.0, ratio), 4)


class EvidenceItem(BaseModel):
    chunk_id: str
    source: str
    relevance_score: float
    excerpt: str = ""


class StageLatency(BaseModel):
    classify_ms: float = 0.0
    process_ms: float = 0.0
    optimize_ms: float = 0.0
    answerability_ms: float = 0.0
    routing_ms: float = 0.0
    provider_ms: float = 0.0
    total_ms: float = 0.0


class CompletionResponse(BaseModel):
    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    fallback_used: bool = False
    provider_used: str = ""
    model_used: str = ""
    token_metrics: TokenMetrics = Field(default_factory=TokenMetrics)
    evidence_map: list[EvidenceItem] = Field(default_factory=list)
    stage_latency: StageLatency = Field(default_factory=StageLatency)
    warnings: list[str] = Field(default_factory=list)
    trace_id: str = ""
    request_id: str = ""


class OptimizeResponse(BaseModel):
    optimized_context: str
    token_metrics: TokenMetrics = Field(default_factory=TokenMetrics)
    evidence_map: list[EvidenceItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvaluateResponse(BaseModel):
    relevance_score: float = Field(ge=0.0, le=1.0)
    faithfulness_score: float = Field(ge=0.0, le=1.0)
    completeness_score: float = Field(ge=0.0, le=1.0)
    overall_score: float = Field(ge=0.0, le=1.0)
    reasoning: str = ""
    warnings: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    checks: dict[str, Any] = Field(default_factory=dict)


class MetricsSnapshot(BaseModel):
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    cache_hits: int = 0
    fallback_count: int = 0
    avg_compression_ratio: float = 0.0
    avg_latency_ms: float = 0.0
    total_tokens_saved: int = 0
    total_cost_usd: float = 0.0
    provider_breakdown: dict[str, int] = Field(default_factory=dict)
