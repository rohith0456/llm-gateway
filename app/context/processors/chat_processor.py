"""
Chat history processor.
- Keeps recent turns verbatim
- Summarizes older turns into a compact history
- Detects speaker format (user/assistant, human/ai, etc.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.api.schemas import EvidenceItem
from app.context.processors.base import BaseProcessor, ProcessorResult
from app.context.token_estimator import estimate_tokens

_SPEAKER_RE = re.compile(
    r"^(?P<speaker>user|assistant|human|ai|bot|system|you|me|[A-Z][a-z]+)\s*[:\-\|]\s*",
    re.IGNORECASE | re.MULTILINE,
)

# How many recent turns to keep verbatim
_RECENT_TURNS_TO_KEEP = 6


@dataclass
class ChatTurn:
    speaker: str
    content: str
    turn_index: int


def _parse_turns(text: str) -> list[ChatTurn]:
    """Parse chat history into structured turns."""
    turns: list[ChatTurn] = []
    lines = text.splitlines()

    current_speaker = "unknown"
    current_lines: list[str] = []
    turn_idx = 0

    for line in lines:
        m = _SPEAKER_RE.match(line)
        if m:
            if current_lines:
                content = "\n".join(current_lines).strip()
                if content:
                    turns.append(ChatTurn(
                        speaker=current_speaker,
                        content=content,
                        turn_index=turn_idx,
                    ))
                    turn_idx += 1
            current_speaker = m.group("speaker").lower()
            # Rest of the line after the speaker prefix
            rest = line[m.end():].strip()
            current_lines = [rest] if rest else []
        else:
            current_lines.append(line)

    if current_lines:
        content = "\n".join(current_lines).strip()
        if content:
            turns.append(ChatTurn(
                speaker=current_speaker,
                content=content,
                turn_index=turn_idx,
            ))

    # If no turns parsed (no speaker markers), treat each paragraph as a turn
    if not turns:
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
        for idx, para in enumerate(paragraphs):
            turns.append(ChatTurn(
                speaker="user" if idx % 2 == 0 else "assistant",
                content=para,
                turn_index=idx,
            ))

    return turns


def _summarize_old_turns(turns: list[ChatTurn]) -> str:
    """
    Create a compact summary of older turns.
    Extracts: key topics, decisions, entities mentioned, questions asked.
    """
    if not turns:
        return ""

    topics: list[str] = []
    questions: list[str] = []

    for turn in turns:
        content = turn.content
        # Extract short representative phrase (first sentence)
        first_sentence = re.split(r"[.!?]", content)[0].strip()
        if len(first_sentence) > 10:
            topics.append(f"{turn.speaker}: {first_sentence[:100]}")

        # Detect questions
        if "?" in content:
            question_matches = re.findall(r"[^.!?]*\?", content)
            for q in question_matches[:2]:
                q_stripped = q.strip()
                if len(q_stripped) > 10:
                    questions.append(q_stripped[:100])

    summary_parts = [f"[EARLIER CONVERSATION SUMMARY ({len(turns)} turns)]"]

    if topics:
        summary_parts.append("Key exchanges:")
        for t in topics[:6]:
            summary_parts.append(f"  - {t}")

    if questions:
        summary_parts.append("Questions discussed:")
        for q in questions[:4]:
            summary_parts.append(f"  - {q}")

    summary_parts.append("[END SUMMARY]")
    return "\n".join(summary_parts)


class ChatProcessor(BaseProcessor):
    @property
    def source_type(self) -> str:
        return "chat"

    def process(self, text: str, query: str) -> ProcessorResult:
        token_before = estimate_tokens(text)

        if not text.strip():
            return ProcessorResult(
                processed_text=text,
                token_count_before=token_before,
                token_count_after=token_before,
            )

        turns = _parse_turns(text)

        if not turns:
            return ProcessorResult(
                processed_text=text,
                notes=["Could not parse chat turns — returned as-is"],
                token_count_before=token_before,
                token_count_after=token_before,
            )

        notes: list[str] = []

        if len(turns) <= _RECENT_TURNS_TO_KEEP:
            # Short history — return as-is but normalized
            processed_lines: list[str] = []
            for turn in turns:
                processed_lines.append(f"{turn.speaker.capitalize()}: {turn.content}")
            processed = "\n\n".join(processed_lines)
            token_after = estimate_tokens(processed)
            return ProcessorResult(
                processed_text=processed,
                notes=[f"Chat history has {len(turns)} turns — kept verbatim"],
                token_count_before=token_before,
                token_count_after=token_after,
            )

        # Split: old turns to summarize, recent turns to keep verbatim
        old_turns = turns[:-_RECENT_TURNS_TO_KEEP]
        recent_turns = turns[-_RECENT_TURNS_TO_KEEP:]

        summary = _summarize_old_turns(old_turns)
        notes.append(f"Summarized {len(old_turns)} older turns, kept {len(recent_turns)} recent turns verbatim")

        # Build output
        output_parts: list[str] = [summary, ""]

        evidence: list[EvidenceItem] = []
        for idx, turn in enumerate(recent_turns):
            formatted = f"{turn.speaker.capitalize()}: {turn.content}"
            output_parts.append(formatted)

            evidence.append(
                EvidenceItem(
                    chunk_id=f"chat_turn_{turn.turn_index:04d}",
                    source_ref=f"Turn {turn.turn_index + 1} ({turn.speaker})",
                    relevance_score=0.7 + (idx / len(recent_turns)) * 0.3,  # Recent = more relevant
                    excerpt=turn.content[:200],
                )
            )

        processed = "\n\n".join(output_parts)
        token_after = estimate_tokens(processed)

        return ProcessorResult(
            processed_text=processed,
            evidence_items=evidence,
            notes=notes,
            token_count_before=token_before,
            token_count_after=token_after,
        )
