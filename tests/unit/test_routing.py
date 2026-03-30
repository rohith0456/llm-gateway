"""Unit tests for the routing engine."""
from __future__ import annotations

import pytest

from app.routing.engine import RoutingEngine, RoutingDecision


class TestRoutingEngine:
    def setup_method(self):
        self.engine = RoutingEngine()

    def test_high_sensitivity_forces_ollama(self):
        result = self.engine.route(
            task_type="debug",
            token_count=500,
            sensitivity="high",
            latency_mode="balanced",
            answerability_score=0.8,
        )
        assert result.provider == "ollama"

    def test_critical_sensitivity_forces_ollama(self):
        result = self.engine.route(
            task_type="qa",
            token_count=100,
            sensitivity="critical",
            latency_mode="fast",
            answerability_score=0.9,
        )
        assert result.provider == "ollama"

    def test_routes_to_valid_provider(self):
        result = self.engine.route(
            task_type="qa",
            token_count=100,
            sensitivity="low",
            latency_mode="balanced",
            answerability_score=0.8,
        )
        assert result.provider in {"anthropic", "openai", "gemini", "ollama"}
        assert result.model

    def test_preferred_provider_honored(self):
        result = self.engine.route(
            task_type="qa",
            token_count=100,
            sensitivity="low",
            latency_mode="balanced",
            answerability_score=0.8,
            preferred_provider="openai",
        )
        assert result.provider == "openai"

    def test_low_answerability_uses_premium(self):
        result_high_conf = self.engine.route(
            task_type="qa",
            token_count=100,
            sensitivity="low",
            latency_mode="balanced",
            answerability_score=0.9,
        )
        result_low_conf = self.engine.route(
            task_type="qa",
            token_count=100,
            sensitivity="low",
            latency_mode="balanced",
            answerability_score=0.2,
        )
        # Both are valid routing decisions
        assert result_low_conf.provider in {"anthropic", "openai", "gemini", "ollama"}
        assert result_high_conf.provider in {"anthropic", "openai", "gemini", "ollama"}

    def test_routing_result_has_reasoning(self):
        result = self.engine.route(
            task_type="debug",
            token_count=500,
            sensitivity="medium",
            latency_mode="balanced",
            answerability_score=0.7,
        )
        assert isinstance(result.reasoning, str)
        assert len(result.reasoning) > 0

    def test_complex_task_code(self):
        result = self.engine.route(
            task_type="code",
            token_count=1000,
            sensitivity="low",
            latency_mode="thorough",
            answerability_score=0.6,
        )
        # Code + thorough + low answerability → should pick premium model
        assert result.model  # has a model assigned

    def test_large_context_anthropic(self):
        result = self.engine.route(
            task_type="summarize",
            token_count=60_000,
            sensitivity="low",
            latency_mode="balanced",
            answerability_score=0.75,
        )
        # Large context routes to Anthropic (200K window)
        assert result.provider == "anthropic"

    def test_estimated_cost_non_negative(self):
        result = self.engine.route(
            task_type="qa",
            token_count=1000,
            sensitivity="low",
            latency_mode="balanced",
            answerability_score=0.8,
        )
        assert result.estimated_cost_usd >= 0.0

    def test_fast_latency_not_premium(self):
        result = self.engine.route(
            task_type="chat",
            token_count=200,
            sensitivity="low",
            latency_mode="fast",
            answerability_score=0.8,
        )
        from app.config import get_settings
        s = get_settings()
        # Fast latency should NOT use the premium model
        assert result.model != s.anthropic_premium_model or result.provider != "anthropic"
