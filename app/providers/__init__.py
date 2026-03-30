"""Provider registry — returns an adapter by name."""
from __future__ import annotations

from app.providers.base import LLMProvider
from app.providers.anthropic_adapter import AnthropicAdapter
from app.providers.openai_adapter import OpenAIAdapter
from app.providers.gemini_adapter import GeminiAdapter
from app.providers.ollama_adapter import OllamaAdapter

_REGISTRY: dict[str, type[LLMProvider]] = {
    "anthropic": AnthropicAdapter,
    "openai": OpenAIAdapter,
    "gemini": GeminiAdapter,
    "ollama": OllamaAdapter,
}


def get_provider(name: str) -> LLMProvider:
    cls = _REGISTRY.get(name)
    if cls is None:
        raise ValueError(f"Unknown provider: {name!r}. Available: {list(_REGISTRY)}")
    return cls()


__all__ = ["LLMProvider", "get_provider"]
