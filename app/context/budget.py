"""Token budget calculation and context windowing."""
from __future__ import annotations

from app.config import get_settings

settings = get_settings()


def compute_budget(
    requested: int | None,
    query_tokens: int,
    max_provider_ctx: int,
    reserve_for_output: int = 1024,
) -> int:
    """
    Return the token budget available for context (not counting the query or output).

    Strategy:
    - Total window = min(requested or default, max_provider_ctx)
    - Reserve tokens for output + query
    - Remaining = context budget
    """
    total = min(
        requested or settings.default_token_budget,
        max_provider_ctx,
        settings.max_token_budget,
    )
    available = total - query_tokens - reserve_for_output
    return max(256, available)


def split_stable_dynamic(context: str, stable_ratio: float = 0.6) -> tuple[str, str]:
    """
    Split context into a stable (cacheable) prefix and a dynamic suffix.
    The stable prefix contains foundational / reference material.
    The dynamic suffix contains query-specific evidence.
    """
    lines = context.splitlines(keepends=True)
    split_point = max(1, int(len(lines) * stable_ratio))
    stable = "".join(lines[:split_point])
    dynamic = "".join(lines[split_point:])
    return stable, dynamic
