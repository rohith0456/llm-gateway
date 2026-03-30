"""Mock LLM provider and Redis cache for testing."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.providers.base import LLMProvider, ProviderRequest, ProviderResponse


class MockLLMProvider(LLMProvider):
    """Deterministic mock — returns fixed responses, tracks calls."""

    def __init__(
        self,
        provider_name: str = "mock",
        response_content: str = "Mock answer.",
        input_tokens: int = 100,
        output_tokens: int = 50,
        should_fail: bool = False,
        fail_first_n: int = 0,
    ) -> None:
        self._provider_name = provider_name
        self._response_content = response_content
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self._should_fail = should_fail
        self._fail_first_n = fail_first_n
        self._call_count = 0
        self.calls: list[ProviderRequest] = []

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def count_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)

    def supports_caching(self) -> bool:
        return True

    def supports_streaming(self) -> bool:
        return False

    def max_context_tokens(self) -> int:
        return 200_000

    async def send_request(self, request: ProviderRequest) -> ProviderResponse:
        self.calls.append(request)
        self._call_count += 1

        if self._fail_first_n > 0 and self._call_count <= self._fail_first_n:
            raise RuntimeError(f"Simulated transient error (call {self._call_count})")

        if self._should_fail:
            raise RuntimeError("Simulated permanent provider failure")

        return ProviderResponse(
            content=self._response_content,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            model=request.model,
            provider=self._provider_name,
            latency_ms=10.0,
        )


@dataclass
class MockRedisCache:
    """In-memory mock implementing the RedisCache interface."""
    _store: dict[str, Any] = field(default_factory=dict)
    _counters: dict[str, int] = field(default_factory=dict)

    async def get(self, key: str) -> Any | None:
        return self._store.get(key)

    async def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        self._store[key] = value
        return True

    async def delete(self, key: str) -> bool:
        self._store.pop(key, None)
        return True

    async def increment_with_expiry(self, key: str, ttl: int) -> int:
        self._counters[key] = self._counters.get(key, 0) + 1
        return self._counters[key]

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        pass
