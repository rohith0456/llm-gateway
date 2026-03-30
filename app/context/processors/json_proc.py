"""JSON processor — flatten, filter, aggregate."""
from __future__ import annotations

import json
import re
from typing import Any

from app.context.processors.base import BaseProcessor, ProcessedChunk, ProcessorResult

_CHARS_PER_TOKEN = 3.0
_MAX_ARRAY_DISPLAY = 5


def _flatten(obj: Any, prefix: str = "", depth: int = 0) -> dict[str, Any]:
    """Recursively flatten a nested dict/list into dot-notation keys."""
    result: dict[str, Any] = {}
    if depth > 6:
        result[prefix] = str(obj)[:200]
        return result
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else k
            result.update(_flatten(v, key, depth + 1))
    elif isinstance(obj, list):
        if len(obj) <= _MAX_ARRAY_DISPLAY:
            for i, v in enumerate(obj):
                result.update(_flatten(v, f"{prefix}[{i}]", depth + 1))
        else:
            result[f"{prefix}[count]"] = len(obj)
            result.update(_flatten(obj[0], f"{prefix}[0]", depth + 1))
            result.update(_flatten(obj[-1], f"{prefix}[-1]", depth + 1))
    else:
        result[prefix] = obj
    return result


def _score_key(key: str, value: Any, query_lower: str) -> float:
    terms = [t for t in query_lower.split() if len(t) > 2]
    text = f"{key} {value}".lower()
    if not terms:
        return 0.5
    matched = sum(1 for t in terms if t in text)
    return round(min(1.0, matched / len(terms)), 4)


class JSONProcessor(BaseProcessor):
    def process(self, content: str, query: str, budget: int) -> ProcessorResult:
        query_lower = query.lower()
        warnings: list[str] = []

        # Try to parse
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            # Try to extract JSON snippet
            m = re.search(r'(\{.*\}|\[.*\])', content, re.S)
            if m:
                try:
                    data = json.loads(m.group(1))
                    warnings.append("Extracted JSON from mixed content")
                except Exception:
                    data = content
            else:
                data = content

        if isinstance(data, str):
            return ProcessorResult(
                chunks=[ProcessedChunk(
                    chunk_id="json_raw",
                    content=data[:4000],
                    relevance_score=0.5,
                    source_label="json",
                    token_estimate=int(len(data[:4000]) / _CHARS_PER_TOKEN),
                )],
                warnings=["Could not parse as JSON; treating as raw text"],
            )

        flat = _flatten(data)
        chunks: list[ProcessedChunk] = []

        # Group by top-level key
        top_keys: dict[str, dict[str, Any]] = {}
        for k, v in flat.items():
            top = k.split(".")[0].split("[")[0]
            top_keys.setdefault(top, {})[k] = v

        for top, fields in top_keys.items():
            # Render as mini-JSON
            snippet = json.dumps(fields, indent=2, default=str)[:2000]
            score = _score_key(top, snippet, query_lower)
            chunks.append(ProcessedChunk(
                chunk_id=f"json_{top}",
                content=f"# {top}\n{snippet}",
                relevance_score=score,
                source_label="json",
                token_estimate=max(1, int(len(snippet) / _CHARS_PER_TOKEN)),
            ))

        original_tokens = int(len(content) / _CHARS_PER_TOKEN)
        if original_tokens > budget:
            warnings.append(f"JSON ({original_tokens} est. tokens) exceeds budget; top fields selected")

        return ProcessorResult(
            chunks=chunks,
            warnings=warnings,
            metadata={"top_level_keys": list(top_keys.keys()), "original_token_estimate": original_tokens},
        )
