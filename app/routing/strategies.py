"""
Routing strategy definitions.
Each strategy is a pure function: (request_context) → (provider, model, reason).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.api.schemas import CostPreference, LatencyMode, SensitivityLevel, TaskType
from app.config import get_settings
from app.routing.cost_estimator import (
    cheapest_model_for_provider,
    default_model_for_provider,
    premium_model_for_provider,
)


@dataclass
class RoutingCandidate:
    provider: str
    model: str
    reason: str
    priority: int   # Lower = preferred


def route_by_sensitivity(sensitivity: SensitivityLevel) -> RoutingCandidate | None:
    """High-sensitivity data must stay on local model."""
    settings = get_settings()
    threshold = settings.local_routing_sensitivity_threshold

    sensitivity_rank = {"low": 0, "medium": 1, "high": 2}
    threshold_rank = sensitivity_rank.get(threshold, 2)
    request_rank = sensitivity_rank.get(sensitivity.value, 1)

    if request_rank >= threshold_rank and threshold_rank <= 2:
        local = settings.local_provider
        model = default_model_for_provider(local)
        return RoutingCandidate(
            provider=local,
            model=model,
            reason=f"Sensitivity={sensitivity.value} requires local routing",
            priority=0,
        )
    return None


def route_by_task_complexity(task: TaskType, token_count: int) -> RoutingCandidate:
    """
    Simple tasks → cheap model. Complex tasks or large contexts → premium.
    """
    settings = get_settings()

    SIMPLE_TASKS = {TaskType.qa, TaskType.chat, TaskType.extraction, TaskType.summarize}
    COMPLEX_TASKS = {TaskType.debug, TaskType.analysis, TaskType.compare, TaskType.code}

    provider = settings.default_provider

    if token_count > settings.premium_model_token_threshold:
        model = premium_model_for_provider(provider)
        reason = f"Large context ({token_count} tokens) requires premium model"
    elif task in COMPLEX_TASKS:
        model = default_model_for_provider(provider)
        reason = f"Complex task ({task.value}) routed to default model"
    elif task in SIMPLE_TASKS:
        model = cheapest_model_for_provider(provider)
        reason = f"Simple task ({task.value}) routed to fast/cheap model"
    else:
        model = default_model_for_provider(provider)
        reason = f"General task routed to default model"

    return RoutingCandidate(provider=provider, model=model, reason=reason, priority=10)


def route_by_latency_mode(latency_mode: LatencyMode) -> RoutingCandidate:
    """Latency mode adjusts model selection."""
    settings = get_settings()
    provider = settings.default_provider

    if latency_mode == LatencyMode.fast:
        model = cheapest_model_for_provider(provider)
        reason = "Fast latency mode → cheapest/fastest model"
    elif latency_mode == LatencyMode.quality:
        model = premium_model_for_provider(provider)
        reason = "Quality latency mode → premium model"
    else:
        model = default_model_for_provider(provider)
        reason = "Balanced latency mode → default model"

    return RoutingCandidate(provider=provider, model=model, reason=reason, priority=20)


def route_by_cost_preference(cost_pref: CostPreference) -> RoutingCandidate:
    """Cost preference adjusts model selection."""
    settings = get_settings()
    provider = settings.default_provider

    if cost_pref == CostPreference.economy:
        model = cheapest_model_for_provider(provider)
        reason = "Economy cost preference → cheapest model"
    elif cost_pref == CostPreference.performance:
        model = premium_model_for_provider(provider)
        reason = "Performance cost preference → premium model"
    else:
        model = default_model_for_provider(provider)
        reason = "Standard cost preference → default model"

    return RoutingCandidate(provider=provider, model=model, reason=reason, priority=30)


def route_fallback(original_provider: str) -> RoutingCandidate:
    """Return fallback provider/model when primary fails."""
    settings = get_settings()
    fallback_provider = settings.fallback_provider
    if fallback_provider == original_provider:
        # If original was the fallback, try a different one
        all_providers = ["anthropic", "openai", "gemini", "ollama"]
        candidates = [p for p in all_providers if p != original_provider]
        fallback_provider = candidates[0] if candidates else "ollama"

    model = default_model_for_provider(fallback_provider)
    return RoutingCandidate(
        provider=fallback_provider,
        model=model,
        reason=f"Fallback from {original_provider}",
        priority=100,
    )
