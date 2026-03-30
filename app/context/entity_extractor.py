"""
Entity and relation extractor.
Regex-based — no spacy dependency. Extracts:
- PII-adjacent: emails, IPs, phone numbers, UUIDs
- Technical: error codes, HTTP methods, file paths, URLs
- Temporal: timestamps, durations
- Domain: user IDs, trace IDs, request IDs

Returns a normalized entity map used by answerability + relevance ranker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class ExtractedEntities:
    emails: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    file_paths: list[str] = field(default_factory=list)
    timestamps: list[str] = field(default_factory=list)
    error_codes: list[str] = field(default_factory=list)
    http_methods: list[str] = field(default_factory=list)
    uuids: list[str] = field(default_factory=list)
    user_ids: list[str] = field(default_factory=list)
    exception_types: list[str] = field(default_factory=list)
    function_names: list[str] = field(default_factory=list)
    # Key-value pairs extracted from structured lines
    key_values: dict[str, str] = field(default_factory=dict)

    def all_entity_strings(self) -> set[str]:
        result: set[str] = set()
        for lst in [
            self.emails, self.ips, self.urls, self.file_paths,
            self.timestamps, self.error_codes, self.http_methods,
            self.uuids, self.user_ids, self.exception_types, self.function_names,
        ]:
            result.update(lst)
        result.update(self.key_values.keys())
        result.update(self.key_values.values())
        return result


# ── Compiled patterns ─────────────────────────────────────────────────────────

_RE_EMAIL = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
)
_RE_IP = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"
)
_RE_URL = re.compile(
    r"https?://[^\s\"\'\>\<\)\(]+"
)
_RE_FILE_PATH = re.compile(
    r"(?:/[a-zA-Z0-9._\-]+){2,}\.(?:py|js|ts|go|java|cpp|c|rb|log|txt|json|yaml|yml|toml|cfg|ini|sh|sql|xml|html|md)"
)
_RE_WIN_PATH = re.compile(
    r"[A-Z]:\\(?:[a-zA-Z0-9._\- ]+\\)*[a-zA-Z0-9._\- ]+\.[a-zA-Z]{2,5}"
)
_RE_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?"
)
_RE_HTTP_CODE = re.compile(
    r"\bHTTP[/ ]\d\.\d\s+(\d{3})\b|\b(4\d\d|5\d\d)\b"
)
_RE_HTTP_METHOD = re.compile(
    r"\b(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)\b"
)
_RE_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_RE_USER_ID = re.compile(
    r"\b(?:user(?:Id|_id|ID)?|userId|uid|account(?:Id|_id)?)\s*[=:]\s*([a-zA-Z0-9_\-\.@]+)"
)
_RE_EXCEPTION = re.compile(
    r"\b([A-Z][a-zA-Z]+(?:Error|Exception|Fault|Warning|Panic))\b"
)
_RE_FUNCTION = re.compile(
    r"\b(?:def |function |func )\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\("
)
_RE_KEY_VALUE = re.compile(
    r'(?:^|\s)([a-zA-Z_][a-zA-Z0-9_]{1,30})\s*[=:]\s*"?([^\s"\';\n]{1,80})"?'
)


def extract_entities(text: str) -> ExtractedEntities:
    """Extract all entity types from text."""
    entities = ExtractedEntities()

    entities.emails = list(dict.fromkeys(_RE_EMAIL.findall(text)))[:20]
    entities.ips = list(dict.fromkeys(_RE_IP.findall(text)))[:20]
    entities.urls = list(dict.fromkeys(_RE_URL.findall(text)))[:20]

    paths = list(dict.fromkeys(_RE_FILE_PATH.findall(text) + _RE_WIN_PATH.findall(text)))
    entities.file_paths = paths[:20]

    entities.timestamps = list(dict.fromkeys(_RE_TIMESTAMP.findall(text)))[:30]

    http_codes = []
    for m in _RE_HTTP_CODE.finditer(text):
        code = m.group(1) or m.group(2)
        if code:
            http_codes.append(code)
    entities.error_codes = list(dict.fromkeys(http_codes))[:20]

    entities.http_methods = list(dict.fromkeys(_RE_HTTP_METHOD.findall(text)))
    entities.uuids = list(dict.fromkeys(_RE_UUID.findall(text)))[:20]

    user_ids = [m.group(1) for m in _RE_USER_ID.finditer(text)]
    entities.user_ids = list(dict.fromkeys(user_ids))[:20]

    entities.exception_types = list(dict.fromkeys(_RE_EXCEPTION.findall(text)))[:20]
    entities.function_names = list(dict.fromkeys(_RE_FUNCTION.findall(text)))[:20]

    kv: dict[str, str] = {}
    for m in _RE_KEY_VALUE.finditer(text):
        key, val = m.group(1), m.group(2)
        if len(key) > 2 and key.lower() not in {"the", "and", "for", "not", "are", "this"}:
            kv[key] = val
    entities.key_values = dict(list(kv.items())[:50])

    return entities


def normalize_long_ids(text: str) -> tuple[str, dict[str, str]]:
    """
    Replace long opaque IDs (UUIDs, hex strings, long base64) with short placeholders.
    Returns (normalized_text, id_map) where id_map maps placeholder → original value.
    Preserves traceability by keeping the map.
    """
    id_map: dict[str, str] = {}
    counter = [0]

    def replace_uuid(m: re.Match) -> str:
        original = m.group(0)
        if original not in id_map.values():
            counter[0] += 1
            placeholder = f"<ID_{counter[0]:04d}>"
            id_map[placeholder] = original
        else:
            # Find existing placeholder
            for k, v in id_map.items():
                if v == original:
                    return k
        return f"<ID_{counter[0]:04d}>"

    normalized = _RE_UUID.sub(replace_uuid, text)

    # Also replace long hex strings (≥16 hex chars)
    _RE_LONG_HEX = re.compile(r"\b[0-9a-f]{16,64}\b")
    def replace_hex(m: re.Match) -> str:
        original = m.group(0)
        if original not in id_map.values():
            counter[0] += 1
            placeholder = f"<HEX_{counter[0]:04d}>"
            id_map[placeholder] = original
            return placeholder
        for k, v in id_map.items():
            if v == original:
                return k
        return original

    normalized = _RE_LONG_HEX.sub(replace_hex, normalized)

    return normalized, id_map
