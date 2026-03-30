"""Log processor — dedup, group, pattern detect."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from app.context.processors.base import BaseProcessor, ProcessedChunk, ProcessorResult

_TIMESTAMP_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
_LEVEL_RE = re.compile(r"\b(ERROR|WARN(?:ING)?|INFO|DEBUG|CRITICAL|FATAL)\b", re.I)
_HEX_ID_RE = re.compile(r'\b[0-9a-f]{8,}\b', re.I)
_LONG_NUM_RE = re.compile(r'\b\d{6,}\b')


def _normalize_line(line: str) -> str:
    """Replace variable parts to allow deduplication."""
    line = _HEX_ID_RE.sub("<ID>", line)
    line = _LONG_NUM_RE.sub("<NUM>", line)
    line = _TIMESTAMP_RE.sub("<TS>", line)
    return line.strip()


def _line_hash(normalized: str) -> str:
    return hashlib.md5(normalized.encode()).hexdigest()[:8]


def _relevance(line: str, query_lower: str) -> float:
    score = 0.0
    level_m = _LEVEL_RE.search(line)
    if level_m:
        lvl = level_m.group(1).upper()
        score += {"ERROR": 0.9, "CRITICAL": 1.0, "FATAL": 1.0, "WARN": 0.6, "WARNING": 0.6, "INFO": 0.3, "DEBUG": 0.1}.get(lvl, 0.2)
    # Query term overlap
    query_terms = [t for t in query_lower.split() if len(t) > 3]
    line_lower = line.lower()
    matched = sum(1 for t in query_terms if t in line_lower)
    if query_terms:
        score += 0.4 * (matched / len(query_terms))
    return min(1.0, score)


class LogsProcessor(BaseProcessor):
    def process(self, content: str, query: str, budget: int) -> ProcessorResult:
        lines = content.splitlines()
        query_lower = query.lower()

        # Group by normalized fingerprint
        groups: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for idx, line in enumerate(lines):
            if not line.strip():
                continue
            norm = _normalize_line(line)
            key = _line_hash(norm)
            groups[key].append((idx, line))

        chunks: list[ProcessedChunk] = []
        chars_per_token = 3.8

        for key, occurrences in groups.items():
            count = len(occurrences)
            # Take first and last occurrence
            representative = occurrences[0][1]
            if count > 1:
                last = occurrences[-1][1]
                display = f"{representative}\n  ... [{count} occurrences, last: {last}]"
            else:
                display = representative

            rel = _relevance(representative, query_lower)
            chunks.append(
                ProcessedChunk(
                    chunk_id=f"log_{key}",
                    content=display,
                    relevance_score=rel,
                    source_label="logs",
                    token_estimate=max(1, int(len(display) / chars_per_token)),
                )
            )

        warnings: list[str] = []
        original_tokens = int(len(content) / chars_per_token)
        after_tokens = sum(c.token_estimate for c in chunks)
        if original_tokens > budget:
            warnings.append(
                f"Log context ({original_tokens} est. tokens) exceeds budget ({budget}); top-ranked lines selected"
            )

        return ProcessorResult(
            chunks=chunks,
            warnings=warnings,
            metadata={
                "original_lines": len(lines),
                "deduplicated_groups": len(chunks),
                "original_token_estimate": original_tokens,
                "compressed_token_estimate": after_tokens,
            },
        )
