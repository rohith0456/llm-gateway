"""Answerability engine — checks if the context is sufficient to answer the query."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class AnswerabilityResult:
    score: float          # 0.0 – 1.0
    is_sufficient: bool
    missing_entities: list[str]
    reasoning: str


def _extract_query_entities(query: str) -> list[str]:
    """Pull nouns, capitalized terms, and quoted phrases from the query."""
    entities: list[str] = []
    # Quoted phrases
    entities.extend(re.findall(r'"([^"]+)"', query))
    entities.extend(re.findall(r"'([^']+)'", query))
    # CamelCase / ALL_CAPS identifiers
    entities.extend(re.findall(r'\b[A-Z][a-zA-Z0-9_]+\b', query))
    entities.extend(re.findall(r'\b[A-Z_]{3,}\b', query))
    # Error codes / patterns
    entities.extend(re.findall(r'\b(?:error|exception|ERR)[_\s]?\w+\b', query, re.I))
    # De-duplicate, lowercase for matching
    seen: set[str] = set()
    result: list[str] = []
    for e in entities:
        k = e.lower().strip()
        if k and k not in seen:
            seen.add(k)
            result.append(e)
    return result[:20]  # cap at 20


def _evidence_density(context: str) -> float:
    """Heuristic: ratio of informative lines vs total lines."""
    if not context.strip():
        return 0.0
    lines = [l for l in context.splitlines() if l.strip()]
    informative = sum(
        1 for l in lines
        if len(l.strip()) > 30 and not l.strip().startswith(("#", "//", "/*", "*"))
    )
    return min(1.0, informative / max(1, len(lines)))


def check_answerability(
    query: str,
    context: str,
    threshold: float | None = None,
) -> AnswerabilityResult:
    from app.config import get_settings
    if threshold is None:
        threshold = get_settings().answerability_threshold

    if not context.strip():
        return AnswerabilityResult(
            score=0.1,
            is_sufficient=False,
            missing_entities=[],
            reasoning="Context is empty.",
        )

    ctx_lower = context.lower()
    entities = _extract_query_entities(query)
    missing: list[str] = []

    # Check which entities are mentioned in context
    found = 0
    for ent in entities:
        if ent.lower() in ctx_lower:
            found += 1
        else:
            missing.append(ent)

    entity_score = (found / len(entities)) if entities else 0.8
    density_score = _evidence_density(context)
    length_score = min(1.0, len(context.split()) / 200)

    # Weighted combination
    score = (entity_score * 0.5) + (density_score * 0.3) + (length_score * 0.2)
    score = round(min(1.0, score), 4)

    reasoning_parts = []
    if entities:
        reasoning_parts.append(f"{found}/{len(entities)} query entities found in context")
    reasoning_parts.append(f"evidence density={density_score:.2f}")
    if missing:
        reasoning_parts.append(f"missing: {missing[:5]}")

    return AnswerabilityResult(
        score=score,
        is_sufficient=score >= threshold,
        missing_entities=missing,
        reasoning="; ".join(reasoning_parts),
    )
