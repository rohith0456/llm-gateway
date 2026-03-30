"""Inbound request models."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


TaskType = Literal["qa", "debug", "summarize", "compare", "code", "chat", "extract", "general"]
SourceType = Literal["logs", "code", "document", "json", "chat", "mixed"]
LatencyMode = Literal["fast", "balanced", "thorough"]
SensitivityLevel = Literal["low", "medium", "high", "critical"]


class CompletionRequest(BaseModel):
    task: TaskType = "general"
    source_type: SourceType = "mixed"
    query: str = Field(..., min_length=1, max_length=32_000)
    context: str = Field(default="", max_length=500_000)
    latency_mode: LatencyMode = "balanced"
    sensitivity: SensitivityLevel = "medium"
    tenant_id: str = "default"
    preferred_provider: str | None = None
    token_budget: int | None = None
    stream: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_budget(self) -> "CompletionRequest":
        from app.config import get_settings
        s = get_settings()
        if self.token_budget is not None:
            if self.token_budget < 256:
                raise ValueError("token_budget must be at least 256")
            if self.token_budget > s.max_token_budget:
                raise ValueError(f"token_budget cannot exceed {s.max_token_budget}")
        return self


class OptimizeRequest(BaseModel):
    source_type: SourceType = "mixed"
    context: str = Field(..., min_length=1, max_length=500_000)
    query: str = Field(default="", max_length=32_000)
    token_budget: int | None = None
    tenant_id: str = "default"


class EvaluateRequest(BaseModel):
    query: str = Field(..., min_length=1)
    context: str = Field(..., min_length=1)
    answer: str = Field(..., min_length=1)
    tenant_id: str = "default"
