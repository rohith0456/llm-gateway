"""Policy & Security Engine — PII redaction, tenant isolation, blocked content."""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PII Patterns
# ---------------------------------------------------------------------------
_PII_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("email",      re.compile(r'\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b')),
    ("phone",      re.compile(r'\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b')),
    ("ssn",        re.compile(r'\b\d{3}-\d{2}-\d{4}\b')),
    ("credit_card",re.compile(r'\b(?:\d{4}[-\s]?){3}\d{4}\b')),
    ("api_key",    re.compile(r'\b(?:sk|pk|api|key)[-_]?[A-Za-z0-9]{20,}\b', re.I)),
    ("ipv4",       re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')),
    ("bearer_token",re.compile(r'\bBearer\s+[A-Za-z0-9\-._~+/]+=*\b')),
    ("aws_key",    re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b')),
]

# ---------------------------------------------------------------------------
# Blocked content keywords (enterprise denylist)
# ---------------------------------------------------------------------------
_BLOCKED_KEYWORDS: set[str] = {
    "DROP TABLE", "DELETE FROM", "TRUNCATE TABLE",
    "rm -rf", "format c:", "sudo rm",
}


@dataclass
class PolicyResult:
    text: str
    redactions: list[dict] = field(default_factory=list)
    blocked: bool = False
    block_reason: str = ""
    warnings: list[str] = field(default_factory=list)


class PolicyEngine:
    def __init__(self) -> None:
        from app.config import get_settings
        self._settings = get_settings()

    def _redact_pii(self, text: str) -> tuple[str, list[dict]]:
        redactions: list[dict] = []
        for pii_type, pattern in _PII_PATTERNS:
            def _replacer(m: re.Match, t: str = pii_type) -> str:
                original = m.group()
                placeholder = f"[REDACTED_{t.upper()}_{hashlib.md5(original.encode()).hexdigest()[:6]}]"
                redactions.append({"type": t, "placeholder": placeholder})
                return placeholder
            text = pattern.sub(_replacer, text)
        return text, redactions

    def _check_blocked(self, text: str) -> str | None:
        text_upper = text.upper()
        for kw in _BLOCKED_KEYWORDS:
            if kw.upper() in text_upper:
                return kw
        return None

    def enforce(
        self,
        text: str,
        sensitivity: str = "medium",
        tenant_id: str = "default",
    ) -> PolicyResult:
        """
        Apply policy rules to the given text.
        Returns a PolicyResult with redacted text and audit trail.
        """
        # Blocked content check
        blocked_kw = self._check_blocked(text)
        if blocked_kw:
            logger.warning("Blocked content detected for tenant=%s: %s", tenant_id, blocked_kw)
            return PolicyResult(
                text=text,
                blocked=True,
                block_reason=f"Blocked keyword detected: {blocked_kw!r}",
            )

        # PII redaction based on sensitivity
        redacted = text
        redactions: list[dict] = []
        if sensitivity in ("medium", "high", "critical"):
            redacted, redactions = self._redact_pii(text)
            if redactions:
                logger.info(
                    "Redacted %d PII items for tenant=%s sensitivity=%s",
                    len(redactions), tenant_id, sensitivity,
                )

        warnings: list[str] = []
        if redactions:
            warnings.append(f"PII redaction applied: {len(redactions)} item(s) replaced")

        return PolicyResult(
            text=redacted,
            redactions=redactions,
            blocked=False,
            warnings=warnings,
        )

    def validate_tenant(self, tenant_id: str) -> bool:
        allowed = self._settings.allowed_tenants
        if not allowed:  # No restriction configured
            return True
        return tenant_id in allowed

    def validate_provider(self, provider: str, sensitivity: str) -> bool:
        """Force local/sensitive data to Ollama."""
        if sensitivity in ("high", "critical"):
            return provider == "ollama"
        return True
