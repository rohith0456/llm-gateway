"""
Mutable pipeline context — passed through all stages of a request.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from uuid import UUID

from app.api.schemas import (
    CostPreference,
    EvidenceItem,
    LatencyMode,
    PipelineStageMetric,
    RoutingDecision,
    SensitivityLevel,
    SourceType,
    TaskType,
    TokenMetrics,
)
from app.context.answerability import AnswerabilityResult


@dataclass
class PipelineContext:
    # ── Request inputs ────────────────────────────────────────────────────────
    request_id: UUID
    tenant_id: str
    task: TaskType
    source_type: SourceType
    query: str
    context: str
    system_prompt: str
    latency_mode: LatencyMode
    sensitivity: SensitivityLevel
    cost_preference: CostPreference
    preferred_provider: str | None
    preferred_model: str | None
    temperature: float
    max_tokens: int

    # ── Pipeline state (mutated as stages run) ────────────────────────────────
    redacted_query: str = ""
    redacted_context: str = ""
    redacted_fields: list[str] = field(default_factory=list)
    policy_warnings: list[str] = field(default_factory=list)

    optimized_context: str = ""
    stable_prefix: str = ""
    dynamic_suffix: str = ""
    raw_tokens: int = 0
    optimized_tokens: int = 0

    answerability: AnswerabilityResult | None = None
    evidence_items: list[EvidenceItem] = field(default_factory=list)

    provider: str = ""
    model: str = ""
    routing_reason: str = ""
    fallback_used: bool = False
    fallback_reason: str = ""

    # ── Output ────────────────────────────────────────────────────────────────
    answer: str = ""
    output_tokens: int = 0
    confidence: float = 0.0
    cost_usd: float = 0.0
    cache_hit: bool = False

    # ── Observability ─────────────────────────────────────────────────────────
    warnings: list[str] = field(default_factory=list)
    stage_timings: list[PipelineStageMetric] = field(default_factory=list)
    error: str | None = None

    # ── Internal timing ───────────────────────────────────────────────────────
    _stage_start: float = field(default_factory=time.perf_counter, repr=False)
    _pipeline_start: float = field(default_factory=time.perf_counter, repr=False)

    def start_stage(self, name: str) -> None:
        self._stage_start = time.perf_counter()

    def end_stage(self, name: str, tokens_in: int = 0, tokens_out: int = 0, notes: str = "") -> None:
        duration_ms = (time.perf_counter() - self._stage_start) * 1000
        self.stage_timings.append(
            PipelineStageMetric(
                stage=name,
                duration_ms=round(duration_ms, 2),
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                notes=notes,
            )
        )

    @property
    def total_latency_ms(self) -> float:
        return (time.perf_counter() - self._pipeline_start) * 1000

    def build_token_metrics(self) -> TokenMetrics:
        return TokenMetrics(
            raw_tokens=self.raw_tokens,
            optimized_tokens=self.optimized_tokens,
            output_tokens=self.output_tokens,
            estimated_cost_usd=self.cost_usd,
        )

    def build_routing_decision(self) -> RoutingDecision:
        return RoutingDecision(
            provider=self.provider,
            model=self.model,
            reason=self.routing_reason,
            fallback_used=self.fallback_used,
            fallback_reason=self.fallback_reason,
        )
