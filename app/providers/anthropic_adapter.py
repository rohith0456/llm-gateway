"""Anthropic Claude adapter."""
from __future__ import annotations

import logging
import time

import anthropic

from app.config import get_settings
from app.providers.base import LLMProvider, ProviderRequest, ProviderResponse

logger = logging.getLogger(__name__)
settings = get_settings()

# Rough token approximation when the SDK is not available for counting
_CHARS_PER_TOKEN = 3.8


class AnthropicAdapter(LLMProvider):
    def __init__(self) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    @property
    def provider_name(self) -> str:
        return "anthropic"

    def count_tokens(self, text: str) -> int:
        return max(1, int(len(text) / _CHARS_PER_TOKEN))

    def supports_caching(self) -> bool:
        return True

    def supports_streaming(self) -> bool:
        return True

    def max_context_tokens(self) -> int:
        return 200_000

    def cost_per_1k_input(self) -> float:
        return settings.cost_anthropic_haiku_input

    def cost_per_1k_output(self) -> float:
        return settings.cost_anthropic_haiku_output

    async def send_request(self, request: ProviderRequest) -> ProviderResponse:
        t0 = time.monotonic()
        try:
            response = await self._client.messages.create(
                model=request.model,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
                system=request.system_prompt,
                messages=request.messages,
            )
            latency_ms = (time.monotonic() - t0) * 1000
            content = response.content[0].text if response.content else ""
            return ProviderResponse(
                content=content,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                model=response.model,
                provider=self.provider_name,
                latency_ms=latency_ms,
                raw={"stop_reason": response.stop_reason},
            )
        except anthropic.APIStatusError as exc:
            logger.error("Anthropic API error: %s", exc)
            raise
        except Exception as exc:
            logger.error("Anthropic unexpected error: %s", exc)
            raise
