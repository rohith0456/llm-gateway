"""Routing Engine — selects provider + model based on task, tokens, sensitivity, cost."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from app.config import get_settings
from app.models.request import LatencyMode, SensitivityLevel, TaskType

logger = logging.getLogger(__name__)
settings = get_settings()


# Complexity scoring per task type
_TASK_COMPLEXITY: dict[str, float] = {
    "qa": 0.3,
    "debug": 0.7,
    "summarize": 0.4,
    "compare": 0.6,
    "code": 0.8,
    "chat": 0.2,
    "extract": 0.4,
    "general": 0.3,
}


@dataclass
class RoutingDecision:
    provider: str
    model: str
    reasoning: str
    estimated_cost_usd: float = 0.0


class RoutingEngine:
    def __init__(self) -> None:
        self._settings = get_settings()

    def route(
        self,
        task_type: TaskType,
        token_count: int,
        sensitivity: SensitivityLevel,
        latency_mode: LatencyMode,
        answerability_score: float,
        preferred_provider: str | None = None,
        cost_mode: str = "balanced",
    ) -> RoutingDecision:
        """
        Select provider + model.
        Priority order:
        1. Sensitivity lock (high/critical → ollama)
        2. Preferred provider (if set and valid)
        3. Answerability fallback (low score → premium model)
        4. Task complexity + token count
        5. Latency/cost preference
        """
        # 1. Sensitivity override
        if sensitivity in ("high", "critical"):
            logger.info("Routing to Ollama due to sensitivity=%s", sensitivity)
            return RoutingDecision(
                provider="ollama",
                model=self._settings.ollama_default_model,
                reasoning=f"Sensitivity={sensitivity}: forced local model",
                estimated_cost_usd=0.0,
            )

        # 2. Preferred provider
        if preferred_provider and preferred_provider in ("anthropic", "openai", "gemini", "ollama"):
            model, cost = self._pick_model(preferred_provider, task_type, token_count, latency_mode, answerability_score)
            return RoutingDecision(
                provider=preferred_provider,
                model=model,
                reasoning=f"User-preferred provider={preferred_provider}",
                estimated_cost_usd=cost,
            )

        complexity = _TASK_COMPLEXITY.get(task_type, 0.3)

        # 3. Answerability fallback — use premium model
        if answerability_score < 0.5 or complexity >= 0.7:
            provider = self._settings.default_provider
            if latency_mode == "fast":
                model = self._get_default_model(provider)
            else:
                model = self._get_premium_model(provider)
            cost = self._estimate_cost(provider, model, token_count)
            return RoutingDecision(
                provider=provider,
                model=model,
                reasoning=f"complexity={complexity:.1f} or low answerability={answerability_score:.2f}: premium model",
                estimated_cost_usd=cost,
            )

        # 4. Large context → prefer Gemini or Anthropic
        if token_count > 50_000:
            provider = "anthropic"  # 200K context
            model = self._settings.anthropic_default_model
            cost = self._estimate_cost(provider, model, token_count)
            return RoutingDecision(
                provider=provider,
                model=model,
                reasoning=f"Large context ({token_count} tokens): Anthropic long-context",
                estimated_cost_usd=cost,
            )

        # 5. Cost mode
        if latency_mode == "fast" or cost_mode == "cheap":
            provider = self._settings.default_provider
            model = self._get_default_model(provider)
        elif latency_mode == "thorough" or cost_mode == "quality":
            provider = self._settings.default_provider
            model = self._get_premium_model(provider)
        else:
            provider = self._settings.default_provider
            model = self._get_default_model(provider)

        cost = self._estimate_cost(provider, model, token_count)
        return RoutingDecision(
            provider=provider,
            model=model,
            reasoning=f"Standard routing: task={task_type} latency={latency_mode}",
            estimated_cost_usd=cost,
        )

    def _pick_model(
        self, provider: str, task_type: TaskType,
        token_count: int, latency_mode: LatencyMode, ans_score: float
    ) -> tuple[str, float]:
        complexity = _TASK_COMPLEXITY.get(task_type, 0.3)
        use_premium = (complexity >= 0.7 or ans_score < 0.5) and latency_mode != "fast"
        if use_premium:
            model = self._get_premium_model(provider)
        else:
            model = self._get_default_model(provider)
        cost = self._estimate_cost(provider, model, token_count)
        return model, cost

    def _get_default_model(self, provider: str) -> str:
        mapping = {
            "anthropic": self._settings.anthropic_default_model,
            "openai": self._settings.openai_default_model,
            "gemini": self._settings.gemini_default_model,
            "ollama": self._settings.ollama_default_model,
        }
        return mapping.get(provider, self._settings.anthropic_default_model)

    def _get_premium_model(self, provider: str) -> str:
        mapping = {
            "anthropic": self._settings.anthropic_premium_model,
            "openai": self._settings.openai_premium_model,
            "gemini": self._settings.gemini_premium_model,
            "ollama": self._settings.ollama_default_model,
        }
        return mapping.get(provider, self._settings.anthropic_premium_model)

    def _estimate_cost(self, provider: str, model: str, tokens: int) -> float:
        s = self._settings
        costs = {
            ("anthropic", s.anthropic_default_model): (s.cost_anthropic_haiku_input, s.cost_anthropic_haiku_output),
            ("anthropic", s.anthropic_premium_model): (s.cost_anthropic_opus_input, s.cost_anthropic_opus_output),
            ("openai", s.openai_default_model): (s.cost_openai_mini_input, s.cost_openai_mini_output),
            ("openai", s.openai_premium_model): (s.cost_openai_4o_input, s.cost_openai_4o_output),
        }
        inp, out = costs.get((provider, model), (0.0, 0.0))
        # Estimate: input = tokens, output = 512 avg
        return round(tokens / 1000 * inp + 0.512 * out, 6)
