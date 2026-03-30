"""Base processor interface."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field


@dataclass
class ProcessedChunk:
    chunk_id: str
    content: str
    relevance_score: float = 0.0
    source_label: str = ""
    token_estimate: int = 0


@dataclass
class ProcessorResult:
    chunks: list[ProcessedChunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    def to_context_string(self, budget: int) -> str:
        """Assemble chunks into a single context string within token budget."""
        parts: list[str] = []
        used = 0
        for chunk in sorted(self.chunks, key=lambda c: -c.relevance_score):
            if used + chunk.token_estimate > budget:
                break
            parts.append(chunk.content)
            used += chunk.token_estimate
        return "\n\n".join(parts)


class BaseProcessor(abc.ABC):
    @abc.abstractmethod
    def process(self, content: str, query: str, budget: int) -> ProcessorResult:
        """Process raw content and return ranked, compressed chunks."""
        ...
