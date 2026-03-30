"""
Deduplication and redundancy collapse engine.

Strategies:
1. Exact duplicate lines → keep one + count
2. Near-duplicate lines (edit distance) → keep representative + count
3. Repeated structured events (log lines with same pattern) → collapse
4. Repeated JSON objects with same shape → aggregate
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass


@dataclass
class CollapseResult:
    text: str               # Deduplicated/collapsed text
    removed_count: int      # Number of duplicate items removed
    collapse_notes: list[str]  # Human-readable notes about what was collapsed


def _line_fingerprint(line: str) -> str:
    """Normalize a log line to a structural fingerprint by removing variable parts."""
    # Remove timestamps
    line = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", "<TS>", line)
    # Remove UUIDs
    line = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", "<UUID>", line)
    # Remove IPs
    line = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<IP>", line)
    # Remove numbers (keep structure)
    line = re.sub(r"\b\d+\b", "<N>", line)
    # Remove quoted strings
    line = re.sub(r'"[^"]{0,100}"', '<STR>', line)
    line = re.sub(r"'[^']{0,100}'", "<STR>", line)
    # Normalize whitespace
    return re.sub(r"\s+", " ", line).strip().lower()


def deduplicate_lines(
    text: str,
    max_per_group: int = 5,
    similarity_threshold: float = 0.85,
) -> CollapseResult:
    """
    Collapse repeated/near-duplicate lines.
    Keeps up to max_per_group representative examples per pattern group.
    """
    lines = text.splitlines()
    if not lines:
        return CollapseResult(text=text, removed_count=0, collapse_notes=[])

    # Group lines by fingerprint
    groups: dict[str, list[tuple[int, str]]] = {}
    for idx, line in enumerate(lines):
        if not line.strip():
            # Keep blank lines as-is (structural separators)
            fp = f"__blank_{idx}__"
        else:
            fp = _line_fingerprint(line)
        groups.setdefault(fp, []).append((idx, line))

    output_lines: list[str] = []
    removed = 0
    notes: list[str] = []

    for fp, group in groups.items():
        if fp.startswith("__blank_"):
            # Only keep one blank line per consecutive run
            output_lines.append("")
            continue

        if len(group) == 1:
            output_lines.append(group[0][1])
        elif len(group) <= max_per_group:
            for _, line in group:
                output_lines.append(line)
        else:
            # Keep first max_per_group examples, summarize the rest
            for _, line in group[:max_per_group]:
                output_lines.append(line)
            extra = len(group) - max_per_group
            removed += extra
            # Add collapse annotation
            sample_line = group[0][1][:80].strip()
            annotation = f"[... {extra} similar lines omitted. Pattern: {sample_line!r} ...]"
            output_lines.append(annotation)
            notes.append(f"Collapsed {extra} lines matching pattern: {sample_line[:60]!r}")

    return CollapseResult(
        text="\n".join(output_lines),
        removed_count=removed,
        collapse_notes=notes,
    )


def deduplicate_chunks(chunks: list[str], similarity_threshold: float = 0.85) -> list[str]:
    """
    Remove near-duplicate text chunks.
    Uses MinHash-inspired approach: compare sets of 3-grams.
    """
    if not chunks:
        return chunks

    def ngrams(text: str, n: int = 3) -> frozenset[str]:
        tokens = text.lower().split()
        return frozenset(" ".join(tokens[i:i+n]) for i in range(len(tokens) - n + 1))

    def jaccard(a: frozenset, b: frozenset) -> float:
        if not a and not b:
            return 1.0
        union = a | b
        if not union:
            return 0.0
        return len(a & b) / len(union)

    kept: list[str] = []
    kept_ngrams: list[frozenset] = []

    for chunk in chunks:
        chunk_ng = ngrams(chunk)
        is_dup = any(
            jaccard(chunk_ng, existing) >= similarity_threshold
            for existing in kept_ngrams
        )
        if not is_dup:
            kept.append(chunk)
            kept_ngrams.append(chunk_ng)

    return kept


def collapse_repeated_events(text: str) -> CollapseResult:
    """
    Detect patterns like 'Connection refused' repeated many times
    and collapse to 'Connection refused (×42 occurrences)'.
    """
    lines = text.splitlines()
    fp_counter: Counter[str] = Counter()
    fp_to_original: dict[str, str] = {}

    for line in lines:
        if line.strip():
            fp = _line_fingerprint(line)
            fp_counter[fp] += 1
            if fp not in fp_to_original:
                fp_to_original[fp] = line

    output: list[str] = []
    emitted: set[str] = set()
    removed = 0
    notes: list[str] = []

    for line in lines:
        fp = _line_fingerprint(line) if line.strip() else "__blank__"
        count = fp_counter.get(fp, 1)

        if not line.strip():
            output.append("")
            continue

        if fp in emitted:
            removed += 1
            continue

        emitted.add(fp)
        if count > 1:
            output.append(f"{line}  [×{count}]")
            removed += count - 1
            notes.append(f"Event occurred ×{count}: {line[:80].strip()!r}")
        else:
            output.append(line)

    return CollapseResult(
        text="\n".join(output),
        removed_count=removed,
        collapse_notes=notes,
    )
