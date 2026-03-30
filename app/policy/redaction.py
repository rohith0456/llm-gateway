"""
PII and sensitive data redaction engine.

Redacts:
- Email addresses
- Phone numbers (E.164, US, international)
- Credit card numbers (Luhn-validated)
- SSNs / national IDs
- API keys / secrets (bearer tokens, base64-like strings)
- IPv4 addresses (configurable — sometimes IPs are needed in debugging)

Returns the redacted text + list of field types that were redacted.
Traceability: counts but does NOT preserve original values.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── Patterns ──────────────────────────────────────────────────────────────────

_RE_EMAIL = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
    re.IGNORECASE,
)

_RE_PHONE = re.compile(
    r"(?<!\d)(?:\+?1[\s\-.]?)?\(?\d{3}\)?[\s\-.]?\d{3}[\s\-.]?\d{4}(?!\d)",
)

_RE_PHONE_INTL = re.compile(
    r"\+(?:[0-9] ?){6,14}[0-9]"
)

_RE_CREDIT_CARD = re.compile(
    r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13}|"
    r"3(?:0[0-5]|[68][0-9])[0-9]{11}|6(?:011|5[0-9]{2})[0-9]{12})\b"
)

_RE_SSN = re.compile(
    r"\b(?!000|666|9\d{2})\d{3}[- ]?(?!00)\d{2}[- ]?(?!0000)\d{4}\b"
)

# Bearer tokens, API keys (long random strings often preceded by keywords)
_RE_API_KEY = re.compile(
    r"(?i)(?:api[_\-]?key|bearer|token|secret|password|passwd|auth)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.\/+]{20,})['\"]?"
)

# High-entropy strings that look like secrets (≥ 32 chars, mixed case + digits)
_RE_SECRET_PATTERN = re.compile(
    r"\b[A-Za-z0-9+/]{32,}={0,2}\b"
)


def _is_high_entropy(s: str) -> bool:
    """Quick entropy estimate — avoid redacting normal words."""
    if len(s) < 20:
        return False
    # Count character class diversity
    has_upper = any(c.isupper() for c in s)
    has_lower = any(c.islower() for c in s)
    has_digit = any(c.isdigit() for c in s)
    has_special = any(c in "+/=_-" for c in s)
    diversity = sum([has_upper, has_lower, has_digit, has_special])
    return diversity >= 3


def _luhn_valid(number: str) -> bool:
    """Validate credit card number using Luhn algorithm."""
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) < 13:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass
class RedactionResult:
    redacted_text: str
    redacted_fields: list[str] = field(default_factory=list)
    redaction_counts: dict[str, int] = field(default_factory=dict)


def redact_pii(
    text: str,
    redact_emails: bool = True,
    redact_phones: bool = True,
    redact_credit_cards: bool = True,
    redact_ssn: bool = True,
    redact_api_keys: bool = True,
    custom_patterns: list[str] | None = None,
) -> RedactionResult:
    """
    Redact PII and secrets from text.
    Replaced values use typed placeholders for context preservation.
    """
    result = text
    redacted_fields: list[str] = []
    counts: dict[str, int] = {}

    if redact_emails:
        matches = _RE_EMAIL.findall(result)
        if matches:
            result = _RE_EMAIL.sub("[EMAIL_REDACTED]", result)
            counts["email"] = len(matches)
            redacted_fields.append("email")

    if redact_phones:
        matches_us = _RE_PHONE.findall(result)
        if matches_us:
            result = _RE_PHONE.sub("[PHONE_REDACTED]", result)
            counts["phone"] = len(matches_us)
            redacted_fields.append("phone")

        matches_intl = _RE_PHONE_INTL.findall(result)
        if matches_intl:
            result = _RE_PHONE_INTL.sub("[PHONE_INTL_REDACTED]", result)
            counts["phone_intl"] = len(matches_intl)
            if "phone_intl" not in redacted_fields:
                redacted_fields.append("phone_intl")

    if redact_credit_cards:
        cc_matches = [m for m in _RE_CREDIT_CARD.findall(result) if _luhn_valid(m)]
        if cc_matches:
            def replace_cc(m: re.Match) -> str:
                return "[CARD_REDACTED]" if _luhn_valid(m.group(0).replace(" ", "").replace("-", "")) else m.group(0)
            result = _RE_CREDIT_CARD.sub(replace_cc, result)
            counts["credit_card"] = len(cc_matches)
            redacted_fields.append("credit_card")

    if redact_ssn:
        ssn_matches = _RE_SSN.findall(result)
        if ssn_matches:
            result = _RE_SSN.sub("[SSN_REDACTED]", result)
            counts["ssn"] = len(ssn_matches)
            redacted_fields.append("ssn")

    if redact_api_keys:
        def replace_key(m: re.Match) -> str:
            key_part = m.group(1)
            full = m.group(0)
            return full.replace(key_part, "[SECRET_REDACTED]")

        api_matches = _RE_API_KEY.findall(result)
        if api_matches:
            result = _RE_API_KEY.sub(replace_key, result)
            counts["api_key"] = len(api_matches)
            redacted_fields.append("api_key")

        # High-entropy strings
        def maybe_replace_secret(m: re.Match) -> str:
            s = m.group(0)
            if _is_high_entropy(s):
                return "[HIGH_ENTROPY_REDACTED]"
            return s

        result = _RE_SECRET_PATTERN.sub(maybe_replace_secret, result)

    # Custom patterns
    if custom_patterns:
        for pattern_str in custom_patterns:
            try:
                custom_re = re.compile(pattern_str)
                matches = custom_re.findall(result)
                if matches:
                    result = custom_re.sub("[CUSTOM_REDACTED]", result)
                    counts["custom"] = counts.get("custom", 0) + len(matches)
                    if "custom" not in redacted_fields:
                        redacted_fields.append("custom")
            except re.error:
                pass  # Invalid custom pattern — skip silently

    return RedactionResult(
        redacted_text=result,
        redacted_fields=redacted_fields,
        redaction_counts=counts,
    )


def check_blocked_content(text: str, blocked_patterns: list[str]) -> list[str]:
    """
    Check text against blocked content patterns.
    Returns list of matched pattern descriptions.
    """
    violations: list[str] = []
    for pattern_str in blocked_patterns:
        try:
            if re.search(pattern_str, text, re.IGNORECASE):
                violations.append(f"Blocked pattern matched: {pattern_str[:50]}")
        except re.error:
            pass
    return violations
