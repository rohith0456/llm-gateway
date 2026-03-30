"""
Logs processor.
- Groups repeated log lines
- Detects error patterns and highlights them
- Preserves time windows around errors
- Collapses noise (INFO heartbeats, health checks)
"""

from __future__ import annotations

import re
from collections import defaultdict

from app.api.schemas import EvidenceItem
from app.context.deduplicator import collapse_repeated_events, deduplicate_lines
from app.context.processors.base import BaseProcessor, ProcessorResult
from app.context.token_estimator import estimate_tokens

# Log levels
_LEVEL_RE = re.compile(
    r"\b(TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL|SEVERE)\b",
    re.IGNORECASE,
)

# Noise patterns to suppress (health checks, routine metrics)
_NOISE_PATTERNS = [
    re.compile(r"GET\s+/health(?:z|check)?", re.IGNORECASE),
    re.compile(r"GET\s+/metrics\b", re.IGNORECASE),
    re.compile(r"GET\s+/ping\b", re.IGNORECASE),
    re.compile(r"\bhealthcheck\b", re.IGNORECASE),
    re.compile(r"\bkeep.?alive\b", re.IGNORECASE),
]

# Error-signal patterns — these lines get priority
_ERROR_PATTERNS = [
    re.compile(r"\b(?:ERROR|FATAL|CRITICAL|SEVERE|EXCEPTION|TRACEBACK)\b", re.IGNORECASE),
    re.compile(r"(?:Exception|Error):\s+\S"),
    re.compile(r"(?:5\d\d)\s+\w"),  # HTTP 5xx
    re.compile(r"\bpanic\b", re.IGNORECASE),
    re.compile(r"\bnull pointer\b", re.IGNORECASE),
    re.compile(r"\bsegfault\b", re.IGNORECASE),
]

_TIMESTAMP_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
)


class LogsProcessor(BaseProcessor):
    @property
    def source_type(self) -> str:
        return "logs"

    def process(self, text: str, query: str) -> ProcessorResult:
        lines = text.splitlines()
        token_before = estimate_tokens(text)

        if not lines:
            return ProcessorResult(
                processed_text=text,
                token_count_before=token_before,
                token_count_after=token_before,
            )

        # Step 1: Filter noise
        filtered, noise_count = self._filter_noise(lines)

        # Step 2: Identify error windows (±5 lines around each error line)
        error_indices = set()
        for idx, line in enumerate(filtered):
            if any(p.search(line) for p in _ERROR_PATTERNS):
                for i in range(max(0, idx - 5), min(len(filtered), idx + 6)):
                    error_indices.add(i)

        # Step 3: Collapse repeated events in non-error lines
        non_error_lines = [
            line for idx, line in enumerate(filtered)
            if idx not in error_indices
        ]
        collapse_result = collapse_repeated_events("\n".join(non_error_lines))
        collapsed_non_error = collapse_result.text.splitlines()

        # Step 4: Rebuild preserving error windows in original order
        # Insert collapsed non-error lines back, maintain ordering
        output_parts: list[str] = []
        non_error_iter = iter(collapsed_non_error)

        for idx, line in enumerate(filtered):
            if idx in error_indices:
                output_parts.append(line)
            else:
                try:
                    collapsed = next(non_error_iter)
                    if collapsed:
                        output_parts.append(collapsed)
                except StopIteration:
                    pass

        # Step 5: Dedup remaining lines
        dedup_result = deduplicate_lines(
            "\n".join(output_parts),
            max_per_group=5,
        )

        # Build evidence items for error lines
        evidence: list[EvidenceItem] = []
        for idx, line in enumerate(filtered):
            if any(p.search(line) for p in _ERROR_PATTERNS):
                ts_match = _TIMESTAMP_RE.search(line)
                ts_str = ts_match.group(0) if ts_match else f"line {idx+1}"
                evidence.append(
                    EvidenceItem(
                        chunk_id=f"log_error_{idx:04d}",
                        source_ref=f"log line {idx+1} at {ts_str}",
                        relevance_score=0.9,
                        excerpt=line[:200],
                    )
                )

        processed = dedup_result.text
        token_after = estimate_tokens(processed)

        notes = []
        if noise_count:
            notes.append(f"Suppressed {noise_count} noise lines (health checks, pings)")
        notes.extend(collapse_result.collapse_notes[:5])
        notes.extend(dedup_result.collapse_notes[:5])
        if dedup_result.removed_count:
            notes.append(f"Deduplicated {dedup_result.removed_count} repeated lines")

        return ProcessorResult(
            processed_text=processed,
            evidence_items=evidence[:10],
            notes=notes,
            token_count_before=token_before,
            token_count_after=token_after,
        )

    def _filter_noise(self, lines: list[str]) -> tuple[list[str], int]:
        """Remove routine noise lines. Returns (filtered_lines, removed_count)."""
        filtered = []
        removed = 0
        for line in lines:
            if any(p.search(line) for p in _NOISE_PATTERNS):
                # Only remove if it's also NOT an error line
                if not any(p.search(line) for p in _ERROR_PATTERNS):
                    removed += 1
                    continue
            filtered.append(line)
        return filtered, removed
