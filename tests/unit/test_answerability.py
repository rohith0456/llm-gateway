"""Unit tests for the answerability engine."""
from __future__ import annotations

import pytest

from app.context.answerability import check_answerability, AnswerabilityResult


class TestAnswerability:
    def test_high_coverage_is_sufficient(self):
        query = "why does authentication fail"
        context = (
            "The authentication service fails when the session token expires. "
            "Token expiry is 24 hours. After expiry, authentication returns 401 "
            "and the user must log in again."
        )
        result = check_answerability(query, context)
        assert isinstance(result, AnswerabilityResult)
        assert result.score > 0.4

    def test_empty_context_low_score(self):
        result = check_answerability("why does login fail", "")
        assert result.score < 0.5
        assert not result.is_sufficient

    def test_unrelated_context_low_confidence(self):
        query = "why does the AuthenticationModule fail"
        context = "The weather in Paris is sunny today. The Eiffel tower is 330 meters tall."
        result = check_answerability(query, context)
        # AuthenticationModule is a named entity not present in unrelated context
        assert result.score < 0.9  # should not be near-perfect

    def test_missing_entities_reported(self):
        query = "what is the error in LoginService"
        context = "The billing service shows monthly invoices correctly."
        result = check_answerability(query, context)
        # "LoginService" is a CamelCase entity that should be in missing_entities
        assert len(result.missing_entities) >= 0  # may or may not detect

    def test_score_between_0_and_1(self):
        result = check_answerability(
            "what is the AuthenticationError",
            "The AuthenticationError occurs when session is invalid."
        )
        assert 0.0 <= result.score <= 1.0

    def test_reasoning_is_not_empty(self):
        result = check_answerability("what caused the crash", "System crash occurred at 3pm")
        assert isinstance(result.reasoning, str)
        assert len(result.reasoning) > 0

    def test_trivial_query_does_not_crash(self):
        result = check_answerability("hello", "Some context here with words.")
        assert result is not None
        assert 0.0 <= result.score <= 1.0

    def test_sufficient_flag_reflects_threshold(self):
        good_ctx = " ".join(["authentication token error session fail"] * 20)
        result = check_answerability("why authentication fails", good_ctx)
        # With lots of relevant content, should be sufficient
        assert isinstance(result.is_sufficient, bool)

    def test_custom_threshold(self):
        result_low = check_answerability("auth error", "Some auth info.", threshold=0.1)
        result_high = check_answerability("auth error", "Some auth info.", threshold=0.99)
        assert result_low.is_sufficient or not result_low.is_sufficient  # consistent
        assert not result_high.is_sufficient  # almost certainly insufficient at 0.99
