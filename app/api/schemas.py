"""
Pydantic v2 request/response schemas for the LLM Gateway API.
"""

from __future__ import annotations

from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Enumerations ──────────────────────────────────────────────────────────────

class TaskType(str, Enum):
    qa = "qa"
    debug = "debug"
    summarize = "summarize"
    compare = "compare"
    code = "code"
    analysis = "analysis"
    chat = "chat"
    extraction = "extraction"
    classification = "classification"
    general = "general"


class SourceType(str, Enum):
    logs = "logs"
    code = "code"
    document = "document"
    json = "json"
    chat = "chat"
    text = "text"
    auto = "auto"   # Classifier will detect


class LatencyMode(str, Enum):
    fast = "fast"           # cheapest/fastest model, minimal optimization
    balanced = "balanced"   # default: cost-quality tradeoff
    quality = "quality"     # best model, thorough optimization


class SensitivityLevel(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"       # Forces local/on-prem routing


class CostPreference(str, Enum):
    economy = "economy"
    standard = "standard"
    performance = "performance"


# ── Shared sub-models ─────────────────────────────────────────────────────────

class TokenMetrics(BaseModel):
    raw_tokens: int = 0
    optimized_tokens: int = 0
    output_tokens: int = 0
    compression_ratio: float = 0.0
    estimated_cost_usd: float = 0.0

    @model_validator(mode="after")
    def compute_ratio(self) -> "TokenMetrics":
        if self.raw_tokens > 0:
            self.compression_ratio = round(self.optimized_tokens / self.raw_tokens, 4)
        return self


class EvidenceItem(BaseModel):
    chunk_id: str
    source_ref: str         # e.g. "line 42-55", "function login()", "section 3.2"
    relevance_score: float
    excerpt: str            # Short representative excerpt (≤200 chars)


class PipelineStageMetric(BaseModel):
    stage: str
    duration_ms: float
    tokens_in: int = 0
    tokens_out: int = 0
    notes: str = ""


class RoutingDecision(BaseModel):
    provider: str
    model: str
    reason: str
    fallback_used: bool = False
    fallback_reason: str = ""


# ── Request models ────────────────────────────────────────────────────────────

class CompleteRequest(BaseModel):
    task: TaskType = TaskType.general
    source_type: SourceType = SourceType.auto
    query: str = Field(..., min_length=1, max_length=32_000)
    context: str = Field(default="", max_length=500_000)
    system_prompt: str = Field(default="", max_length=10_000)
    latency_mode: LatencyMode = LatencyMode.balanced
    sensitivity: SensitivityLevel = SensitivityLevel.medium
    cost_preference: CostPreference = CostPreference.standard
    # Caller may pin a specific provider/model; gateway may still override
    preferred_provider: str | None = None
    preferred_model: str | None = None
    # Per-request LLM params
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=1, le=16_384)
    # Tenant context (injected by middleware if JWT present)
    tenant_id: str = "default"
    request_id: UUID = Field(default_factory=uuid4)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("query")
    @classmethod
    def strip_query(cls, v: str) -> str:
        return v.strip()


class OptimizeRequest(BaseModel):
    """Optimize context without calling an LLM — returns the compacted context pack."""
    task: TaskType = TaskType.general
    source_type: SourceType = SourceType.auto
    query: str = Field(..., min_length=1, max_length=32_000)
    context: str = Field(..., min_length=1, max_length=500_000)
    sensitivity: SensitivityLevel = SensitivityLevel.medium
    tenant_id: str = "default"
    request_id: UUID = Field(default_factory=uuid4)


class EvaluateRequest(BaseModel):
    """Evaluate answerability of a context against a query."""
    query: str = Field(..., min_length=1, max_length=32_000)
    context: str = Field(..., min_length=1, max_length=500_000)
    tenant_id: str = "default"
    request_id: UUID = Field(default_factory=uuid4)


# ── Response models ───────────────────────────────────────────────────────────

class CompleteResponse(BaseModel):
    request_id: UUID
    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    fallback_used: bool = False
    routing: RoutingDecision
    token_metrics: TokenMetrics
    evidence_map: list[EvidenceItem] = Field(default_factory=list)
    pipeline_stages: list[PipelineStageMetric] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    redacted_fields: list[str] = Field(default_factory=list)


class OptimizeResponse(BaseModel):
    request_id: UUID
    optimized_context: str
    stable_prefix: str      # Cacheable portion
    dynamic_suffix: str     # Query-dependent portion
    token_metrics: TokenMetrics
    evidence_map: list[EvidenceItem] = Field(default_factory=list)
    detected_task: TaskType
    detected_source: SourceType
    warnings: list[str] = Field(default_factory=list)
    redacted_fields: list[str] = Field(default_factory=list)


class EvaluateResponse(BaseModel):
    request_id: UUID
    answerable: bool
    confidence: float = Field(ge=0.0, le=1.0)
    missing_entities: list[str] = Field(default_factory=list)
    coverage_score: float = Field(ge=0.0, le=1.0)
    recommendation: str


class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    providers_available: list[str]
    cache_connected: bool
    db_connected: bool
    uptime_seconds: float


class MetricsSnapshot(BaseModel):
    total_requests: int
    successful_requests: int
    failed_requests: int
    cache_hits: int
    cache_misses: int
    fallback_events: int
    avg_compression_ratio: float
    avg_latency_ms: float
    total_tokens_raw: int
    total_tokens_optimized: int
    total_cost_usd: float
    requests_by_provider: dict[str, int]
    requests_by_task: dict[str, int]


class ErrorResponse(BaseModel):
    request_id: UUID | None = None
    error_code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
