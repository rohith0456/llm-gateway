"""Abstract provider interface — every adapter must implement this."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProviderRequest:
    model: str
    system_prompt: str
    messages: list[dict[str, str]]
    max_tokens: int = 2048
    temperature: float = 0.2
    stream: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderResponse:
    content: str
    input_tokens: int
    output_tokens: int
    model: str
    provider: str
    latency_ms: float = 0.0
    cached: bool = False
    raw: dict[str, Any] = field(default_factory=dict)


class LLMProvider(abc.ABC):
    """Base adapter interface. Each provider must implement all methods."""

    @property
    @abc.abstractmethod
    def provider_name(self) -> str: ...

    @abc.abstractmethod
    def count_tokens(self, text: str) -> int:
        """Estimate token count for the given text."""
        ...

    @abc.abstractmethod
    async def send_request(self, request: ProviderRequest) -> ProviderResponse:
        """Send a completion request and return a normalized response."""
        ...

    @abc.abstractmethod
    def supports_caching(self) -> bool: ...

    @abc.abstractmethod
    def supports_streaming(self) -> bool: ...

    @abc.abstractmethod
    def max_context_tokens(self) -> int: ...

    def cost_per_1k_input(self) -> float:
        return 0.0

    def cost_per_1k_output(self) -> float:
        return 0.0

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens / 1000 * self.cost_per_1k_input()
            + output_tokens / 1000 * self.cost_per_1k_output()
        )
