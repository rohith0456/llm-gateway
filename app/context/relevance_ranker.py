"""
Relevance ranker.
Splits context into chunks and ranks by TF-IDF similarity to the query.
Preserves top-K most relevant chunks while maintaining document order.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.api.schemas import EvidenceItem


@dataclass
class RankedChunk:
    chunk_id: str
    text: str
    score: float
    source_ref: str


_STOP_WORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "shall",
    "should", "may", "might", "must", "can", "could", "to", "of", "in",
    "for", "on", "with", "at", "by", "from", "as", "into", "through",
    "it", "its", "this", "that", "these", "those", "i", "you", "we", "they",
    "he", "she", "and", "or", "but", "not", "if", "then", "else", "so",
})


def _tokenize(text: str) -> list[str]:
    """Lowercase, strip punctuation, remove stop words."""
    tokens = re.findall(r"[a-zA-Z0-9_\-\.]+", text.lower())
    return [t for t in tokens if t not in _STOP_WORDS and len(t) > 1]


def _tf(tokens: list[str]) -> dict[str, float]:
    if not tokens:
        return {}
    counts: dict[str, int] = {}
    for t in tokens:
        counts[t] = counts.get(t, 0) + 1
    total = len(tokens)
    return {t: c / total for t, c in counts.items()}


def _idf(term: str, docs: list[list[str]]) -> float:
    df = sum(1 for doc in docs if term in doc)
    if df == 0:
        return 0.0
    return math.log((len(docs) + 1) / (df + 1)) + 1.0


def split_into_chunks(
    text: str,
    chunk_size: int = 500,
    overlap: int = 50,
) -> list[tuple[str, str]]:
    """
    Split text into overlapping chunks.
    Returns list of (chunk_id, chunk_text).
    Chunk boundaries prefer paragraph/line breaks.
    """
    if not text.strip():
        return []

    # Try paragraph splits first
    paragraphs = re.split(r"\n{2,}", text)
    chunks: list[tuple[str, str]] = []
    chunk_idx = 0

    current: list[str] = []
    current_len = 0

    for para in paragraphs:
        para_len = len(para.split())
        if current_len + para_len > chunk_size and current:
            chunk_text = "\n\n".join(current)
            chunks.append((f"chunk_{chunk_idx:04d}", chunk_text))
            chunk_idx += 1
            # Keep last paragraph for overlap
            current = current[-1:] if len(current) > 1 else []
            current_len = sum(len(p.split()) for p in current)

        current.append(para)
        current_len += para_len

    if current:
        chunk_text = "\n\n".join(current)
        chunks.append((f"chunk_{chunk_idx:04d}", chunk_text))

    return chunks if chunks else [(f"chunk_0000", text)]


def rank_chunks(
    query: str,
    chunks: list[tuple[str, str]],
    top_k: int = 20,
) -> list[RankedChunk]:
    """
    Rank chunks by TF-IDF relevance to query.
    Preserves original order among top_k results.
    """
    if not chunks:
        return []

    query_tokens = _tokenize(query)
    if not query_tokens:
        # No meaningful query tokens — return all chunks unranked
        return [
            RankedChunk(
                chunk_id=cid,
                text=text,
                score=1.0,
                source_ref=f"chunk {i+1}/{len(chunks)}",
            )
            for i, (cid, text) in enumerate(chunks[:top_k])
        ]

    # Tokenize all chunks
    tokenized: list[list[str]] = [_tokenize(text) for _, text in chunks]

    scored: list[tuple[int, float]] = []
    for idx, (chunk_id, chunk_text) in enumerate(chunks):
        doc_tokens = tokenized[idx]
        tf = _tf(doc_tokens)
        score = 0.0
        for term in set(query_tokens):
            idf = _idf(term, tokenized)
            score += tf.get(term, 0.0) * idf
        scored.append((idx, score))

    # Sort by score descending, keep top_k
    scored.sort(key=lambda x: x[1], reverse=True)
    top_indices = set(idx for idx, _ in scored[:top_k])

    # Restore original order for the top_k chunks
    results: list[RankedChunk] = []
    for idx, (chunk_id, chunk_text) in enumerate(chunks):
        if idx in top_indices:
            score = next(s for i, s in scored if i == idx)
            results.append(
                RankedChunk(
                    chunk_id=chunk_id,
                    text=chunk_text,
                    score=round(score, 4),
                    source_ref=f"segment {idx+1}/{len(chunks)}",
                )
            )

    return results


def chunks_to_evidence(ranked: list[RankedChunk]) -> list[EvidenceItem]:
    """Convert ranked chunks to API evidence items."""
    return [
        EvidenceItem(
            chunk_id=c.chunk_id,
            source_ref=c.source_ref,
            relevance_score=c.score,
            excerpt=c.text[:200].replace("\n", " "),
        )
        for c in ranked
    ]
