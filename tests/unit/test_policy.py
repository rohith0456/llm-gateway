"""Unit tests for the policy engine."""
from __future__ import annotations

import pytest

from app.policy.engine import PolicyEngine, PolicyResult


class TestPIIRedaction:
    def setup_method(self):
        self.engine = PolicyEngine()

    def test_redacts_email(self):
        result = self.engine.enforce(
            "Contact user@example.com for support.", sensitivity="medium"
        )
        assert "user@example.com" not in result.text
        assert len(result.redactions) > 0
        assert any(r["type"] == "email" for r in result.redactions)

    def test_redacts_phone(self):
        result = self.engine.enforce("Call 555-867-5309 for help.", sensitivity="medium")
        assert "555-867-5309" not in result.text

    def test_does_not_redact_normal_text(self):
        text = "The server returned HTTP 200 OK at 10:30 AM."
        result = self.engine.enforce(text, sensitivity="medium")
        assert result.text == text
        assert result.redactions == []

    def test_redacts_multiple_emails(self):
        result = self.engine.enforce(
            "From: alice@a.com To: bob@b.com", sensitivity="medium"
        )
        email_redactions = [r for r in result.redactions if r["type"] == "email"]
        assert len(email_redactions) >= 2

    def test_redacts_ssn(self):
        result = self.engine.enforce("SSN: 123-45-6789", sensitivity="medium")
        assert "123-45-6789" not in result.text

    def test_redacts_api_key(self):
        result = self.engine.enforce(
            "api_key=sk-abc123def456ghi789jkl", sensitivity="medium"
        )
        assert "sk-abc123def456ghi789jkl" not in result.text

    def test_low_sensitivity_no_redaction(self):
        result = self.engine.enforce("user@example.com", sensitivity="low")
        # Low sensitivity — no redaction applied
        assert result.text == "user@example.com"
        assert result.redactions == []

    def test_empty_text(self):
        result = self.engine.enforce("", sensitivity="medium")
        assert result.text == ""
        assert result.redactions == []


class TestBlockedContent:
    def setup_method(self):
        self.engine = PolicyEngine()

    def test_detects_blocked_sql(self):
        result = self.engine.enforce(
            "SELECT * FROM users; DROP TABLE users;", sensitivity="medium"
        )
        assert result.blocked is True
        assert "DROP TABLE" in result.block_reason.upper()

    def test_allows_safe_text(self):
        result = self.engine.enforce(
            "The authentication service needs fixing.", sensitivity="medium"
        )
        assert result.blocked is False

    def test_blocked_rm_rf(self):
        result = self.engine.enforce("sudo rm -rf /", sensitivity="medium")
        assert result.blocked is True


class TestTenantValidation:
    def setup_method(self):
        self.engine = PolicyEngine()

    def test_default_tenant_allowed_when_no_restriction(self):
        # With empty allowed_tenants list, all tenants are allowed
        assert self.engine.validate_tenant("default") is True
        assert self.engine.validate_tenant("any_tenant") is True

    def test_provider_validation_high_sensitivity(self):
        # High sensitivity must use ollama
        assert self.engine.validate_provider("ollama", "high") is True
        assert self.engine.validate_provider("anthropic", "high") is False

    def test_provider_validation_low_sensitivity(self):
        assert self.engine.validate_provider("anthropic", "low") is True
        assert self.engine.validate_provider("openai", "medium") is True
