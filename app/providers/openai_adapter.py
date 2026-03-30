"""OpenAI adapter."""
from __future__ import annotations

import logging
import time

import openai

from app.config import get_settings
from app.providers.base import LLMProvider, ProviderRequest, ProviderResponse

logger = logging.getLogger(__name__)
settings = get_settings()

_CHARS_PER_TOKEN = 4.0


class OpenAIAdapter(LLMProvider):
    def __init__(self) -> None:
        self._client = openai.AsyncOpenAI(api_key=settings.openai_api_key)

    @property
    def provider_name(self) -> str:
        return "openai"

    def count_tokens(self, text: str) -> int:
        return max(1, int(len(text) / _CHARS_PER_TOKEN))

    def supports_caching(self) -> bool:
        return True  # OpenAI prompt-caching on gpt-4o

    def supports_streaming(self) -> bool:
        return True

    def max_context_tokens(self) -> int:
        return 128_000

    def cost_per_1k_input(self) -> float:
        return settings.cost_openai_mini_input

    def cost_per_1k_output(self) -> float:
        return settings.cost_openai_mini_output

    async def send_request(self, request: ProviderRequest) -> ProviderResponse:
        t0 = time.monotonic()
        messages: list[dict] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.extend(request.messages)

        try:
            response = await self._client.chat.completions.create(
                model=request.model,
                messages=messages,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
            )
            latency_ms = (time.monotonic() - t0) * 1000
            content = response.choices[0].message.content or ""
            usage = response.usage
            return ProviderResponse(
                content=content,
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
                model=response.model,
                provider=self.provider_name,
                latency_ms=latency_ms,
                raw={"finish_reason": response.choices[0].finish_reason},
            )
        except openai.APIStatusError as exc:
            logger.error("OpenAI API error: %s", exc)
            raise
        except Exception as exc:
            logger.error("OpenAI unexpected error: %s", exc)
            raise
