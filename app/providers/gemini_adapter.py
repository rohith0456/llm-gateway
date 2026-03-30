"""Google Gemini adapter (httpx-based stub — full implementation ready for GA SDK)."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.config import get_settings
from app.providers.base import LLMProvider, ProviderRequest, ProviderResponse

logger = logging.getLogger(__name__)
settings = get_settings()

_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_CHARS_PER_TOKEN = 4.0


class GeminiAdapter(LLMProvider):
    def __init__(self) -> None:
        self._api_key = settings.gemini_api_key
        self._http = httpx.AsyncClient(timeout=120.0)

    @property
    def provider_name(self) -> str:
        return "gemini"

    def count_tokens(self, text: str) -> int:
        return max(1, int(len(text) / _CHARS_PER_TOKEN))

    def supports_caching(self) -> bool:
        return False

    def supports_streaming(self) -> bool:
        return True

    def max_context_tokens(self) -> int:
        return 1_000_000  # Gemini 1.5 Pro

    async def send_request(self, request: ProviderRequest) -> ProviderResponse:
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY not configured")

        t0 = time.monotonic()
        url = f"{_GEMINI_BASE}/models/{request.model}:generateContent?key={self._api_key}"

        # Build Gemini content list
        contents: list[dict[str, Any]] = []
        if request.system_prompt:
            contents.append({"role": "user", "parts": [{"text": f"[System] {request.system_prompt}"}]})
            contents.append({"role": "model", "parts": [{"text": "Understood."}]})
        for msg in request.messages:
            role = "model" if msg["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": request.max_tokens,
                "temperature": request.temperature,
            },
        }

        try:
            resp = await self._http.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            latency_ms = (time.monotonic() - t0) * 1000

            candidate = data["candidates"][0]
            content = candidate["content"]["parts"][0]["text"]
            usage = data.get("usageMetadata", {})

            return ProviderResponse(
                content=content,
                input_tokens=usage.get("promptTokenCount", 0),
                output_tokens=usage.get("candidatesTokenCount", 0),
                model=request.model,
                provider=self.provider_name,
                latency_ms=latency_ms,
                raw={"finish_reason": candidate.get("finishReason")},
            )
        except httpx.HTTPStatusError as exc:
            logger.error("Gemini HTTP error: %s — %s", exc.response.status_code, exc.response.text)
            raise
        except Exception as exc:
            logger.error("Gemini unexpected error: %s", exc)
            raise

    async def aclose(self) -> None:
        await self._http.aclose()
