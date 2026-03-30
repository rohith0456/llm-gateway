"""
JSON processor.
- Removes unused fields based on query relevance
- Aggregates repeated array entries
- Normalizes deep nesting
- Preserves schema structure
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.api.schemas import EvidenceItem
from app.context.processors.base import BaseProcessor, ProcessorResult
from app.context.token_estimator import estimate_tokens


def _extract_query_field_names(query: str) -> set[str]:
    """Extract potential field names from query text."""
    # camelCase, snake_case, dotted.paths
    words = set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", query))
    # Also try splitting camelCase
    expanded: set[str] = set()
    for w in words:
        expanded.add(w.lower())
        # Split camelCase: userId → user, id
        parts = re.findall(r"[A-Z][a-z]+|[a-z]+", w)
        expanded.update(p.lower() for p in parts)
    return expanded


def _prune_json(
    obj: Any,
    relevant_keys: set[str],
    depth: int = 0,
    max_depth: int = 6,
    max_array_items: int = 3,
) -> Any:
    """
    Recursively prune a JSON object:
    - Keep keys that match relevant_keys or their parents
    - Truncate long arrays to max_array_items + summary
    - Limit nesting depth
    """
    if depth > max_depth:
        return f"[...truncated at depth {max_depth}]"

    if isinstance(obj, dict):
        pruned: dict[str, Any] = {}
        for key, value in obj.items():
            key_lower = key.lower()
            # Always keep: id fields, timestamps, status, error fields
            always_keep = any(k in key_lower for k in [
                "id", "error", "status", "time", "date", "code", "message",
                "name", "type", "user", "fail", "result",
            ])
            # Keep if key matches query or always-keep
            if always_keep or key_lower in relevant_keys or not relevant_keys:
                pruned[key] = _prune_json(value, relevant_keys, depth + 1, max_depth, max_array_items)
        return pruned

    if isinstance(obj, list):
        if not obj:
            return obj
        if len(obj) <= max_array_items:
            return [_prune_json(item, relevant_keys, depth + 1, max_depth, max_array_items) for item in obj]
        # Keep first max_array_items, summarize rest
        items = [_prune_json(item, relevant_keys, depth + 1, max_depth, max_array_items)
                 for item in obj[:max_array_items]]
        items.append(f"[...{len(obj) - max_array_items} more items omitted]")
        return items

    if isinstance(obj, str) and len(obj) > 200:
        return obj[:200] + f"...[{len(obj) - 200} chars truncated]"

    return obj


def _aggregate_array_entries(obj: Any, relevant_keys: set[str]) -> Any:
    """
    For top-level arrays, detect if entries share the same schema
    and aggregate statistics (count, distinct values).
    """
    if not isinstance(obj, list) or len(obj) < 5:
        return obj

    # Check if all items are dicts with same keys
    if not all(isinstance(item, dict) for item in obj):
        return obj

    all_keys = set()
    for item in obj:
        all_keys.update(item.keys())

    if not all_keys:
        return obj

    # Aggregate: count, sample first 3, list distinct values for small-cardinality fields
    aggregated: dict[str, Any] = {
        "__aggregated_count": len(obj),
        "__sample": obj[:3],
    }
    for key in sorted(all_keys)[:20]:  # Max 20 fields
        values = [item.get(key) for item in obj if key in item]
        unique_vals = list(dict.fromkeys(str(v) for v in values if v is not None))
        if len(unique_vals) <= 5:
            aggregated[f"{key}__distinct_values"] = unique_vals
        else:
            aggregated[f"{key}__sample_values"] = unique_vals[:3]

    return aggregated


class JSONProcessor(BaseProcessor):
    @property
    def source_type(self) -> str:
        return "json"

    def process(self, text: str, query: str) -> ProcessorResult:
        token_before = estimate_tokens(text)

        if not text.strip():
            return ProcessorResult(
                processed_text=text,
                token_count_before=token_before,
                token_count_after=token_before,
            )

        relevant_keys = _extract_query_field_names(query)
        evidence: list[EvidenceItem] = []
        notes: list[str] = []

        # Try to parse as JSON
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            # Try to extract JSON objects/arrays from mixed text
            json_blocks = re.findall(r"[\{\[][\s\S]+?[\}\]]", text)
            if not json_blocks:
                # Not JSON — return as-is
                return ProcessorResult(
                    processed_text=text,
                    notes=["Content does not appear to be valid JSON — returned as-is"],
                    token_count_before=token_before,
                    token_count_after=token_before,
                )
            # Process the largest block
            largest = max(json_blocks, key=len)
            try:
                data = json.loads(largest)
                notes.append("Extracted JSON block from mixed-content text")
            except json.JSONDecodeError:
                return ProcessorResult(
                    processed_text=text,
                    notes=["Could not parse JSON — returned as-is"],
                    token_count_before=token_before,
                    token_count_after=token_before,
                )

        # Aggregate if top-level array
        if isinstance(data, list):
            data = _aggregate_array_entries(data, relevant_keys)
            if isinstance(data, dict) and "__aggregated_count" in data:
                notes.append(f"Aggregated {data['__aggregated_count']} array entries")
                evidence.append(
                    EvidenceItem(
                        chunk_id="json_array_aggregate",
                        source_ref="Top-level array aggregate",
                        relevance_score=0.8,
                        excerpt=f"Array of {data['__aggregated_count']} items with keys: "
                                + ", ".join(str(k) for k in list(data.keys())[:8] if not k.startswith("__")),
                    )
                )

        # Prune irrelevant fields
        pruned = _prune_json(data, relevant_keys)

        # Serialize back
        try:
            processed = json.dumps(pruned, indent=2, default=str)
        except Exception:
            processed = text

        if len(relevant_keys) > 0:
            notes.append(f"Focused on fields matching query: {', '.join(sorted(relevant_keys)[:10])}")

        token_after = estimate_tokens(processed)
        if token_after < token_before:
            notes.append(f"JSON pruned: {token_before} → {token_after} tokens")

        return ProcessorResult(
            processed_text=processed,
            evidence_items=evidence,
            notes=notes,
            token_count_before=token_before,
            token_count_after=token_after,
        )
