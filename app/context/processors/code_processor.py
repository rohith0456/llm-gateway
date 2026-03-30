"""
Code processor.
- Slices by relevant functions/classes
- Removes unused imports and pure comments
- Keeps functions/classes matching query keywords
"""

from __future__ import annotations

import re

from app.api.schemas import EvidenceItem
from app.context.processors.base import BaseProcessor, ProcessorResult
from app.context.token_estimator import estimate_tokens

_FUNC_RE = re.compile(
    r"^(?:(?:async\s+)?def\s+(\w+)|(?:public|private|protected|static|async)?\s*(?:function\s+)?(\w+)\s*\()",
    re.MULTILINE,
)
_CLASS_RE = re.compile(r"^(?:class|interface|struct|enum)\s+(\w+)", re.MULTILINE)
_IMPORT_RE = re.compile(r"^\s*(?:import|from|require|use|include|#include)\s+", re.MULTILINE)
_COMMENT_LINE_RE = re.compile(r"^\s*(?:#|//|--)\s*[^\!].*$", re.MULTILINE)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_DOCSTRING_RE = re.compile(r'""".*?"""|\'\'\'.*?\'\'\'', re.DOTALL)

# Language detection
_LANGUAGE_HINTS = {
    "python": [r"def \w+\(", r"import \w+", r":\s*$"],
    "javascript": [r"function \w+\(", r"const \w+ =", r"=> {"],
    "java": [r"public class", r"private void", r"@Override"],
    "go": [r"^func \w+", r"^package \w+"],
}


def _detect_language(text: str) -> str:
    for lang, patterns in _LANGUAGE_HINTS.items():
        if sum(1 for p in patterns if re.search(p, text[:2000], re.MULTILINE)) >= 2:
            return lang
    return "unknown"


def _split_into_blocks(text: str) -> list[tuple[str, str, int, int]]:
    """
    Split code into top-level blocks (functions/classes).
    Returns list of (block_type, name, start_line, end_line).
    Uses indentation to detect block boundaries for Python; braces for others.
    """
    lines = text.splitlines()
    blocks: list[tuple[str, str, int, int]] = []
    current_start = 0
    current_name = "__module__"
    current_type = "module"

    for idx, line in enumerate(lines):
        func_match = _FUNC_RE.match(line)
        class_match = _CLASS_RE.match(line)

        if func_match or class_match:
            # Close previous block
            if idx > current_start:
                blocks.append((current_type, current_name, current_start, idx - 1))
            current_start = idx
            if class_match:
                current_name = class_match.group(1)
                current_type = "class"
            elif func_match:
                current_name = func_match.group(1) or func_match.group(2) or "unknown"
                current_type = "function"

    # Last block
    blocks.append((current_type, current_name, current_start, len(lines) - 1))
    return blocks


class CodeProcessor(BaseProcessor):
    @property
    def source_type(self) -> str:
        return "code"

    def process(self, text: str, query: str) -> ProcessorResult:
        token_before = estimate_tokens(text)

        if not text.strip():
            return ProcessorResult(
                processed_text=text,
                token_count_before=token_before,
                token_count_after=token_before,
            )

        # Extract query keywords to determine relevance
        query_lower = query.lower()
        query_words = set(re.findall(r"\w+", query_lower))

        lines = text.splitlines()
        blocks = _split_into_blocks(text)

        # Score each block by query relevance
        relevant_blocks: list[tuple[float, str, str, int, int]] = []
        for btype, bname, bstart, bend in blocks:
            block_text = "\n".join(lines[bstart : bend + 1])
            block_words = set(re.findall(r"\w+", block_text.lower()))

            # Direct name match is a strong signal
            name_match = bname.lower() in query_lower
            # Keyword overlap
            overlap = len(query_words & block_words) / max(len(query_words), 1)
            score = (1.5 if name_match else 0.0) + overlap

            relevant_blocks.append((score, btype, bname, bstart, bend))

        # Sort by score, keep top blocks
        relevant_blocks.sort(key=lambda x: x[0], reverse=True)

        # Always include import block + top scored blocks
        kept_ranges: set[tuple[int, int]] = set()
        import_lines: list[str] = []

        for idx, line in enumerate(lines):
            if _IMPORT_RE.match(line):
                import_lines.append(line)

        # Include blocks with score > 0, up to a reasonable limit
        max_blocks = 10
        included = 0
        for score, btype, bname, bstart, bend in relevant_blocks:
            if score > 0 or included == 0:
                kept_ranges.add((bstart, bend))
                included += 1
            if included >= max_blocks:
                break

        # Build output
        output_sections: list[str] = []

        if import_lines:
            # Deduplicate imports
            seen_imports: set[str] = set()
            unique_imports: list[str] = []
            for imp in import_lines:
                stripped = imp.strip()
                if stripped not in seen_imports:
                    seen_imports.add(stripped)
                    unique_imports.append(imp)
            output_sections.append("\n".join(unique_imports))
            output_sections.append("")

        evidence: list[EvidenceItem] = []
        added_ranges: set[tuple[int, int]] = set()

        for r in sorted(kept_ranges):
            if r in added_ranges:
                continue
            added_ranges.add(r)
            bstart, bend = r
            block_text = "\n".join(lines[bstart : bend + 1])

            # Remove pure comment-only lines (but keep inline comments)
            cleaned = self._remove_pure_comments(block_text)
            output_sections.append(cleaned)

            # Find block name for evidence
            block_name = "unknown"
            for score, btype, bname, bs, be in relevant_blocks:
                if bs == bstart:
                    block_name = f"{btype} {bname}"
                    break

            score_val = next(
                (s for s, _, _, bs, _ in relevant_blocks if bs == bstart), 0.5
            )
            evidence.append(
                EvidenceItem(
                    chunk_id=f"code_{bstart:04d}",
                    source_ref=f"lines {bstart+1}-{bend+1}: {block_name}",
                    relevance_score=min(1.0, round(score_val / 3.0, 3)),
                    excerpt="\n".join(lines[bstart : bstart + 3])[:200],
                )
            )

        processed = "\n\n".join(s for s in output_sections if s.strip())
        token_after = estimate_tokens(processed)

        notes = []
        if import_lines:
            notes.append(f"Deduplicated imports ({len(import_lines)} → {len(output_sections[0].splitlines()) if output_sections else 0})")
        notes.append(f"Kept {len(added_ranges)}/{len(blocks)} code blocks by query relevance")

        return ProcessorResult(
            processed_text=processed,
            evidence_items=evidence[:10],
            notes=notes,
            token_count_before=token_before,
            token_count_after=token_after,
        )

    def _remove_pure_comments(self, code: str) -> str:
        """Remove standalone comment lines while preserving inline comments and docstrings."""
        lines = code.splitlines()
        result = []
        for line in lines:
            stripped = line.strip()
            # Keep empty lines
            if not stripped:
                result.append(line)
                continue
            # Keep lines that are NOT purely a comment
            if _COMMENT_LINE_RE.match(line):
                continue
            result.append(line)
        return "\n".join(result)
