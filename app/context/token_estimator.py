"""
Token budget estimation.
Tries tiktoken first, falls back to character-based heuristic.
"""

from __future__ import annotations

from functools import lru_cache

from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# Characters per token averages (empirical):
# English prose: ~4 chars/token
# Code: ~3.5 chars/token
# JSON: ~3 chars/token
_CHARS_PER_TOKEN = 4.0


@lru_cache(maxsize=1)
def _get_tiktoken_encoder():
    try:
        import tiktoken
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def estimate_tokens(text: str) -> int:
    """Estimate token count. Uses tiktoken if available, else character heuristic."""
    if not text:
        return 0
    enc = _get_tiktoken_encoder()
    if enc is not None:
        try:
            return len(enc.encode(text, disallowed_special=()))
        except Exception:
            pass
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


def estimate_messages_tokens(messages: list[dict[str, str]]) -> int:
    """Estimate total tokens for a list of {role, content} dicts."""
    total = 0
    for msg in messages:
        # ~4 tokens per message for role + structure overhead
        total += 4 + estimate_tokens(msg.get("content", ""))
    total += 2  # reply priming overhead
    return total


def fits_in_budget(text: str, budget_tokens: int) -> bool:
    return estimate_tokens(text) <= budget_tokens


def compute_token_budget(
    max_context: int,
    max_output_tokens: int,
    system_overhead: int = 200,
    safety_margin: float = 0.05,
) -> int:
    """
    Compute how many tokens are available for the context pack.
    Reserves space for output + system prompt + safety margin.
    """
    reserved = max_output_tokens + system_overhead
    available = max_context - reserved
    # Apply safety margin
    budget = int(available * (1.0 - safety_margin))
    return max(1000, budget)
