"""Chat processor — summarize old history, keep recent turns exact."""
from __future__ import annotations

import re
from app.context.processors.base import BaseProcessor, ProcessedChunk, ProcessorResult

_TURN_RE = re.compile(r'^(human|user|assistant|system|ai):\s*', re.I | re.M)
_CHARS_PER_TOKEN = 4.0
_RECENT_TURNS = 6       # Keep last N turns verbatim
_MAX_SUMMARY_CHARS = 500


def _split_turns(content: str) -> list[tuple[str, str]]:
    """Split chat history into (role, message) pairs."""
    turns: list[tuple[str, str]] = []
    parts = _TURN_RE.split(content)
    # parts: ['', 'Human', 'message1', 'Assistant', 'message2', ...]
    i = 1
    while i + 1 < len(parts):
        role = parts[i].strip().lower()
        msg = parts[i + 1].strip()
        if msg:
            turns.append((role, msg))
        i += 2
    if not turns:
        # Fallback: treat whole thing as one block
        turns = [("context", content.strip())]
    return turns


def _summarize_old_turns(turns: list[tuple[str, str]]) -> str:
    """Create a compact summary of older turns."""
    if not turns:
        return ""
    lines: list[str] = []
    for role, msg in turns:
        # Take first sentence or first 120 chars
        first = msg.split(".")[0][:120].strip()
        lines.append(f"[{role}]: {first}...")
    summary = "\n".join(lines)
    if len(summary) > _MAX_SUMMARY_CHARS:
        summary = summary[:_MAX_SUMMARY_CHARS] + "\n[history summarized]"
    return f"<conversation_summary>\n{summary}\n</conversation_summary>"


class ChatProcessor(BaseProcessor):
    def process(self, content: str, query: str, budget: int) -> ProcessorResult:
        turns = _split_turns(content)
        warnings: list[str] = []
        chunks: list[ProcessedChunk] = []

        if len(turns) <= _RECENT_TURNS:
            # All turns fit verbatim
            for idx, (role, msg) in enumerate(turns):
                display = f"[{role}]: {msg}"
                chunks.append(ProcessedChunk(
                    chunk_id=f"chat_turn_{idx}",
                    content=display,
                    relevance_score=0.7 + 0.03 * idx,  # More recent = higher
                    source_label="chat",
                    token_estimate=max(1, int(len(display) / _CHARS_PER_TOKEN)),
                ))
        else:
            old = turns[:-_RECENT_TURNS]
            recent = turns[-_RECENT_TURNS:]

            # Summarize old
            summary = _summarize_old_turns(old)
            chunks.append(ProcessedChunk(
                chunk_id="chat_history_summary",
                content=summary,
                relevance_score=0.4,
                source_label="chat",
                token_estimate=max(1, int(len(summary) / _CHARS_PER_TOKEN)),
            ))
            warnings.append(f"Summarized {len(old)} older chat turns to save tokens")

            # Keep recent verbatim
            for idx, (role, msg) in enumerate(recent):
                display = f"[{role}]: {msg}"
                chunks.append(ProcessedChunk(
                    chunk_id=f"chat_recent_{idx}",
                    content=display,
                    relevance_score=0.7 + 0.05 * idx,
                    source_label="chat",
                    token_estimate=max(1, int(len(display) / _CHARS_PER_TOKEN)),
                ))

        original_tokens = int(len(content) / _CHARS_PER_TOKEN)
        return ProcessorResult(
            chunks=chunks,
            warnings=warnings,
            metadata={
                "total_turns": len(turns),
                "summarized_turns": max(0, len(turns) - _RECENT_TURNS),
                "original_token_estimate": original_tokens,
            },
        )
