"""
Document processor.
- Removes boilerplate headers/footers
- Chunks by section
- Keeps citations/references
- Filters low-density sections (mostly whitespace/numbering)
"""

from __future__ import annotations

import re

from app.api.schemas import EvidenceItem
from app.context.processors.base import BaseProcessor, ProcessorResult
from app.context.token_estimator import estimate_tokens

_SECTION_HEADER_RE = re.compile(
    r"^(?:\d+\.?\s+|[IVXLCDM]+\.\s+|#{1,4}\s+|[A-Z][A-Z\s]{3,40}:?\s*)$",
    re.MULTILINE,
)

# Common boilerplate to strip
_BOILERPLATE_PATTERNS = [
    re.compile(r"^Page\s+\d+\s+of\s+\d+\s*$", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^[-_=]{10,}\s*$", re.MULTILINE),
    re.compile(r"^Copyright\s+©?\s*\d{4}", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^All rights reserved\.", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^Confidential\s*[-–]\s*", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^DRAFT\s*$", re.MULTILINE | re.IGNORECASE),
    re.compile(r"^Table of Contents\s*$", re.MULTILINE | re.IGNORECASE),
]

_CITATION_RE = re.compile(r"\[\d+\]|\[[\w,\s]+\d{4}\]|(?:ibid|op\.?\s*cit|et al\.)")
_FOOTNOTE_RE = re.compile(r"^\s*\[\d+\]\s+.+$", re.MULTILINE)


def _strip_boilerplate(text: str) -> str:
    for pattern in _BOILERPLATE_PATTERNS:
        text = pattern.sub("", text)
    # Remove repeated blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_sections(text: str) -> list[tuple[str, str]]:
    """
    Split document into (section_header, section_body) pairs.
    Returns list of (title, content).
    """
    sections: list[tuple[str, str]] = []
    current_header = "Introduction"
    current_body: list[str] = []

    for line in text.splitlines():
        if _SECTION_HEADER_RE.match(line.strip()) and len(line.strip()) > 3:
            if current_body:
                body = "\n".join(current_body).strip()
                if body:
                    sections.append((current_header, body))
            current_header = line.strip()
            current_body = []
        else:
            current_body.append(line)

    if current_body:
        body = "\n".join(current_body).strip()
        if body:
            sections.append((current_header, body))

    return sections if sections else [("Full Document", text)]


def _section_density(text: str) -> float:
    """Ratio of meaningful chars to total chars. Low = mostly whitespace/numbers."""
    if not text:
        return 0.0
    meaningful = len(re.findall(r"[a-zA-Z]", text))
    return meaningful / len(text)


class DocumentProcessor(BaseProcessor):
    @property
    def source_type(self) -> str:
        return "document"

    def process(self, text: str, query: str) -> ProcessorResult:
        token_before = estimate_tokens(text)

        if not text.strip():
            return ProcessorResult(
                processed_text=text,
                token_count_before=token_before,
                token_count_after=token_before,
            )

        # Step 1: Strip boilerplate
        clean_text = _strip_boilerplate(text)

        # Step 2: Extract and preserve citations/footnotes
        citations = _CITATION_RE.findall(clean_text)
        footnotes = _FOOTNOTE_RE.findall(clean_text)

        # Step 3: Split into sections
        sections = _split_sections(clean_text)

        # Step 4: Score sections by query relevance
        query_words = set(re.findall(r"\w+", query.lower()))
        scored_sections: list[tuple[float, str, str]] = []

        for header, body in sections:
            # Skip low-density sections (tables of numbers, etc.)
            if _section_density(body) < 0.3:
                continue

            section_words = set(re.findall(r"\w+", (header + " " + body).lower()))
            overlap = len(query_words & section_words) / max(len(query_words), 1)
            scored_sections.append((overlap, header, body))

        if not scored_sections:
            scored_sections = [(0.5, h, b) for h, b in sections]

        scored_sections.sort(key=lambda x: x[0], reverse=True)

        # Keep top sections (enough for context, preserve all if small)
        total_words = sum(len(b.split()) for _, _, b in scored_sections)
        max_words = 3000  # Rough limit before token budget kicks in

        output_parts: list[str] = []
        evidence: list[EvidenceItem] = []
        words_used = 0

        for idx, (score, header, body) in enumerate(scored_sections):
            body_words = len(body.split())
            if words_used + body_words > max_words and idx > 3:
                break

            section_text = f"## {header}\n{body}" if header else body
            output_parts.append(section_text)
            words_used += body_words

            evidence.append(
                EvidenceItem(
                    chunk_id=f"doc_section_{idx:04d}",
                    source_ref=f"Section: {header[:60]}",
                    relevance_score=min(1.0, round(score + 0.1, 3)),
                    excerpt=body[:200].replace("\n", " "),
                )
            )

        # Append preserved footnotes at the end
        if footnotes:
            output_parts.append("\n--- References ---\n" + "\n".join(footnotes[:20]))

        processed = "\n\n".join(output_parts)
        token_after = estimate_tokens(processed)

        notes = []
        stripped_count = len(sections) - len(scored_sections)
        if stripped_count:
            notes.append(f"Removed {stripped_count} low-density sections")
        notes.append(f"Kept {len(output_parts)} of {len(sections)} sections by relevance")
        if citations:
            notes.append(f"Preserved {len(citations)} citation references")

        return ProcessorResult(
            processed_text=processed,
            evidence_items=evidence[:10],
            notes=notes,
            token_count_before=token_before,
            token_count_after=token_after,
        )
