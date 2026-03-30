"""Code processor — slice to relevant functions/classes, strip dead code."""
from __future__ import annotations

import re
from app.context.processors.base import BaseProcessor, ProcessedChunk, ProcessorResult

_FUNC_RE = re.compile(
    r"(?:^|\n)((?:async\s+)?def\s+\w+[^\n]*(?:\n(?:[ \t]+[^\n]*))*)",
    re.M,
)
_CLASS_RE = re.compile(
    r"(^class\s+\w+[^\n]*(?:\n(?:[ \t][^\n]*))*)",
    re.M,
)
_COMMENT_RE = re.compile(r'^\s*#[^\n]*$', re.M)
_BLANK_LINES_RE = re.compile(r'\n{3,}')
_IMPORT_RE = re.compile(r'^(?:import|from)\s+\S+', re.M)

_CHARS_PER_TOKEN = 3.5


def _strip_comments_and_blanks(code: str) -> str:
    code = _COMMENT_RE.sub("", code)
    code = _BLANK_LINES_RE.sub("\n\n", code)
    return code.strip()


def _score_block(block: str, query_lower: str) -> float:
    terms = [t for t in query_lower.split() if len(t) > 3]
    if not terms:
        return 0.3
    block_lower = block.lower()
    matched = sum(1 for t in terms if t in block_lower)
    return round(min(1.0, 0.2 + 0.8 * matched / len(terms)), 4)


class CodeProcessor(BaseProcessor):
    def process(self, content: str, query: str, budget: int) -> ProcessorResult:
        query_lower = query.lower()
        warnings: list[str] = []

        # Strip inline comments for analysis but preserve structure
        cleaned = _strip_comments_and_blanks(content)

        chunks: list[ProcessedChunk] = []
        seen: set[str] = set()

        # Extract function definitions
        for m in _FUNC_RE.finditer(cleaned):
            block = m.group(1).strip()
            if block in seen:
                continue
            seen.add(block)
            name_m = re.search(r'def\s+(\w+)', block)
            name = name_m.group(1) if name_m else "func"
            score = _score_block(block, query_lower)
            chunks.append(ProcessedChunk(
                chunk_id=f"func_{name}",
                content=block,
                relevance_score=score,
                source_label="code",
                token_estimate=max(1, int(len(block) / _CHARS_PER_TOKEN)),
            ))

        # Extract class definitions (top-level)
        for m in _CLASS_RE.finditer(cleaned):
            block = m.group(1).strip()
            if block in seen:
                continue
            seen.add(block)
            name_m = re.search(r'class\s+(\w+)', block)
            name = name_m.group(1) if name_m else "cls"
            score = _score_block(block, query_lower)
            chunks.append(ProcessedChunk(
                chunk_id=f"class_{name}",
                content=block,
                relevance_score=score,
                source_label="code",
                token_estimate=max(1, int(len(block) / _CHARS_PER_TOKEN)),
            ))

        # If no blocks found, treat as flat code
        if not chunks:
            score = _score_block(cleaned, query_lower)
            chunks.append(ProcessedChunk(
                chunk_id="code_flat",
                content=cleaned[:8000],
                relevance_score=score,
                source_label="code",
                token_estimate=max(1, int(min(len(cleaned), 8000) / _CHARS_PER_TOKEN)),
            ))

        original_tokens = int(len(content) / _CHARS_PER_TOKEN)
        if original_tokens > budget:
            warnings.append(
                f"Code context ({original_tokens} est. tokens) exceeds budget; "
                "only top-scored functions/classes included"
            )

        return ProcessorResult(
            chunks=chunks,
            warnings=warnings,
            metadata={"blocks_found": len(chunks), "original_token_estimate": original_tokens},
        )
