"""
Cost estimation for LLM calls.
Uses published per-token pricing from settings.
"""

from __future__ import annotations

from app.config import get_settings


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """
    Estimate USD cost for a model call.
    Returns 0.0 if model pricing is unknown.
    """
    settings = get_settings()
    pricing = settings.provider_costs.get(model)
    if not pricing:
        return 0.0

    input_cost = (input_tokens / 1_000_000) * pricing["input"]
    output_cost = (output_tokens / 1_000_000) * pricing["output"]
    return round(input_cost + output_cost, 8)


def cheapest_model_for_provider(provider: str) -> str:
    """Return the cheapest model for a given provider (by input token price)."""
    settings = get_settings()

    provider_models: dict[str, str] = {
        "anthropic": settings.anthropic_fast_model,
        "openai": settings.openai_fast_model,
        "gemini": settings.gemini_default_model,
        "ollama": settings.ollama_default_model,
    }
    return provider_models.get(provider, "")


def premium_model_for_provider(provider: str) -> str:
    """Return the premium model for a given provider."""
    settings = get_settings()

    provider_models: dict[str, str] = {
        "anthropic": settings.anthropic_premium_model,
        "openai": settings.openai_premium_model,
        "gemini": "gemini-1.5-pro",
        "ollama": settings.ollama_default_model,
    }
    return provider_models.get(provider, "")


def default_model_for_provider(provider: str) -> str:
    """Return the default (balanced) model for a given provider."""
    settings = get_settings()

    provider_models: dict[str, str] = {
        "anthropic": settings.anthropic_default_model,
        "openai": settings.openai_default_model,
        "gemini": settings.gemini_default_model,
        "ollama": settings.ollama_default_model,
    }
    return provider_models.get(provider, "")
