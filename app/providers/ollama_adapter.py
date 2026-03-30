"""Ollama local model adapter."""
from __future__ import annotations

import logging
import time

import httpx

from app.config import get_settings
from app.providers.base import LLMProvider, ProviderRequest, ProviderResponse

logger = logging.getLogger(__name__)
settings = get_settings()

_CHARS_PER_TOKEN = 3.5


class OllamaAdapter(LLMProvider):
    def __init__(self) -> None:
        self._base_url = settings.ollama_base_url.rstrip("/")
        self._http = httpx.AsyncClient(timeout=300.0)

    @property
    def provider_name(self) -> str:
        return "ollama"

    def count_tokens(self, text: str) -> int:
        return max(1, int(len(text) / _CHARS_PER_TOKEN))

    def supports_caching(self) -> bool:
        return False

    def supports_streaming(self) -> bool:
        return True

    def max_context_tokens(self) -> int:
        return 32_768

    def cost_per_1k_input(self) -> float:
        return 0.0  # Local, no cost

    def cost_per_1k_output(self) -> float:
        return 0.0

    async def send_request(self, request: ProviderRequest) -> ProviderResponse:
        t0 = time.monotonic()
        url = f"{self._base_url}/api/chat"

        messages = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.extend(request.messages)

        payload = {
            "model": request.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }

        try:
            resp = await self._http.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            latency_ms = (time.monotonic() - t0) * 1000

            content = data.get("message", {}).get("content", "")
            prompt_eval = data.get("prompt_eval_count", 0)
            eval_count = data.get("eval_count", 0)

            return ProviderResponse(
                content=content,
                input_tokens=prompt_eval,
                output_tokens=eval_count,
                model=request.model,
                provider=self.provider_name,
                latency_ms=latency_ms,
                raw={"done_reason": data.get("done_reason")},
            )
        except httpx.ConnectError:
            logger.error("Ollama not reachable at %s", self._base_url)
            raise RuntimeError(f"Ollama service unreachable at {self._base_url}")
        except Exception as exc:
            logger.error("Ollama unexpected error: %s", exc)
            raise

    async def aclose(self) -> None:
        await self._http.aclose()
