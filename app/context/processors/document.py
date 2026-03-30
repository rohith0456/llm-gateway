"""Document processor — chunk by section, remove boilerplate."""
from __future__ import annotations

import re
from app.context.processors.base import BaseProcessor, ProcessedChunk, ProcessorResult

_HEADER_RE = re.compile(r'^(#{1,6}\s+.+|[A-Z][A-Z\s]{4,}:?\s*)$', re.M)
_FOOTER_PATTERN = re.compile(
    r'(page\s+\d+\s+of\s+\d+|confidential|all rights reserved|copyright|©)',
    re.I,
)
_BLANK_LINES_RE = re.compile(r'\n{3,}')
_CHARS_PER_TOKEN = 4.0
_MAX_SECTION_CHARS = 3000


def _remove_boilerplate(text: str) -> str:
    lines = [l for l in text.splitlines() if not _FOOTER_PATTERN.search(l)]
    text = "\n".join(lines)
    return _BLANK_LINES_RE.sub("\n\n", text)


def _score_section(text: str, query_lower: str) -> float:
    terms = [t for t in query_lower.split() if len(t) > 3]
    if not terms:
        return 0.3
    tl = text.lower()
    matched = sum(1 for t in terms if t in tl)
    return round(min(1.0, 0.15 + 0.85 * matched / len(terms)), 4)


def _split_sections(text: str) -> list[tuple[str, str]]:
    """Return list of (header, body) pairs."""
    parts = _HEADER_RE.split(text)
    sections: list[tuple[str, str]] = []
    if not parts:
        return [("", text)]
    # Odd indices are headers, even are bodies
    i = 0
    current_header = ""
    while i < len(parts):
        part = parts[i]
        if _HEADER_RE.match(part.strip()):
            current_header = part.strip()
        else:
            if part.strip():
                sections.append((current_header, part.strip()))
            current_header = ""
        i += 1
    return sections or [("", text)]


class DocumentProcessor(BaseProcessor):
    def process(self, content: str, query: str, budget: int) -> ProcessorResult:
        query_lower = query.lower()
        cleaned = _remove_boilerplate(content)
        sections = _split_sections(cleaned)
        warnings: list[str] = []

        chunks: list[ProcessedChunk] = []
        for idx, (header, body) in enumerate(sections):
            # Truncate very long sections
            if len(body) > _MAX_SECTION_CHARS:
                body = body[:_MAX_SECTION_CHARS] + "\n[...truncated]"
                warnings.append(f"Section '{header or idx}' truncated to {_MAX_SECTION_CHARS} chars")

            display = f"### {header}\n{body}" if header else body
            score = _score_section(display, query_lower)
            chunks.append(ProcessedChunk(
                chunk_id=f"doc_sec_{idx}",
                content=display,
                relevance_score=score,
                source_label="document",
                token_estimate=max(1, int(len(display) / _CHARS_PER_TOKEN)),
            ))

        original_tokens = int(len(content) / _CHARS_PER_TOKEN)
        if original_tokens > budget:
            warnings.append(f"Document ({original_tokens} est. tokens) exceeds budget; top sections selected")

        return ProcessorResult(
            chunks=chunks,
            warnings=warnings,
            metadata={"sections": len(chunks), "original_token_estimate": original_tokens},
        )
