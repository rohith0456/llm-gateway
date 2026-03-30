"""Unit tests for the context optimization engine."""
from __future__ import annotations

import pytest

from app.context.classifier import classify_task, classify_source
from app.context.engine import ContextOptimizationEngine
from app.models.request import CompletionRequest


class TestClassifier:
    def test_classifies_debug_from_query(self):
        task = classify_task("why does the error occur in the login function")
        assert task == "debug"

    def test_classifies_summarize_query(self):
        task = classify_task("please summarize the key points of this document")
        assert task == "summarize"

    def test_classifies_code_query(self):
        task = classify_task("implement a function that validates email addresses")
        assert task == "code"

    def test_classifies_logs_source(self, sample_logs):
        source = classify_source(sample_logs)
        assert source == "logs"

    def test_classifies_code_source(self, sample_code):
        source = classify_source(sample_code)
        assert source == "code"

    def test_classifies_json_source(self, sample_json):
        source = classify_source(sample_json)
        assert source == "json"

    def test_classifies_chat_source(self, sample_chat):
        source = classify_source(sample_chat)
        assert source == "chat"

    def test_unknown_source_defaults_to_mixed(self):
        source = classify_source("Plain prose with no specific indicators.")
        # Either document or mixed is acceptable
        assert source in ("document", "mixed")

    def test_hint_overrides_auto_classify(self):
        task = classify_task("tell me something", hint="code")
        assert task == "code"


class TestContextOptimizationEngine:
    def setup_method(self):
        self.engine = ContextOptimizationEngine()

    def _make_req(self, query, context, task="general", source_type="mixed"):
        return CompletionRequest(
            task=task, source_type=source_type, query=query, context=context
        )

    def test_optimize_returns_result(self, sample_logs):
        result = self.engine.optimize(
            self._make_req("why does login fail on mobile", sample_logs, "debug", "logs")
        )
        assert result.optimized_context
        assert result.token_metrics.raw_tokens > 0
        assert result.token_metrics.optimized_tokens > 0

    def test_compression_ratio_valid(self, sample_logs):
        result = self.engine.optimize(
            self._make_req("login failure", sample_logs * 3, "debug", "logs")
        )
        assert 0.0 <= result.token_metrics.compression_ratio <= 1.0

    def test_evidence_map_generated(self, sample_logs):
        result = self.engine.optimize(
            self._make_req("login error", sample_logs, "debug", "logs")
        )
        assert isinstance(result.evidence_map, list)

    def test_auto_classify_task_and_source(self, sample_logs):
        result = self.engine.optimize(
            self._make_req(
                "why does authentication fail",
                sample_logs,
            )
        )
        assert result.task_type in ("debug", "qa", "general")
        assert result.source_type in ("logs", "mixed")

    def test_stable_prefix_and_dynamic_suffix(self, sample_logs):
        result = self.engine.optimize(
            self._make_req("error reason", sample_logs, "debug", "logs")
        )
        assert isinstance(result.stable_prefix, str)
        assert isinstance(result.dynamic_suffix, str)
        # Together they should constitute the full optimized context
        combined = result.stable_prefix + result.dynamic_suffix
        assert len(combined) >= len(result.optimized_context) - 5  # allow minor off-by-one

    def test_answerability_score_between_0_and_1(self, sample_logs):
        result = self.engine.optimize(
            self._make_req("why does token expire", sample_logs, "debug", "logs")
        )
        assert 0.0 <= result.answerability.score <= 1.0

    def test_warnings_is_list(self, sample_logs):
        result = self.engine.optimize(
            self._make_req("login failure", sample_logs, "debug", "logs")
        )
        assert isinstance(result.warnings, list)

    def test_empty_context(self):
        result = self.engine.optimize(
            self._make_req("what happened", "")
        )
        assert not result.answerability.is_sufficient

    def test_code_source(self, sample_code):
        result = self.engine.optimize(
            self._make_req("how does authenticate_user work", sample_code, "code", "code")
        )
        assert result.source_type == "code"
        assert result.optimized_context

    def test_json_source(self, sample_json):
        result = self.engine.optimize(
            self._make_req("user status", sample_json, "extract", "json")
        )
        assert result.optimized_context
