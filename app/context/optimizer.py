"""
Top-level context optimization engine.
Orchestrates: classify → process → dedup → extract entities → rank → build context pack.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.api.schemas import EvidenceItem, SourceType, TaskType
from app.context.answerability import AnswerabilityResult, check_answerability, expand_context_hint
from app.context.classifier import classify_source, classify_task
from app.context.deduplicator import deduplicate_chunks
from app.context.entity_extractor import ExtractedEntities, extract_entities, normalize_long_ids
from app.context.processors import get_processor
from app.context.relevance_ranker import chunks_to_evidence, rank_chunks, split_into_chunks
from app.context.token_estimator import estimate_tokens
from app.observability.logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class OptimizationResult:
    # Final context to send to LLM
    optimized_context: str
    # Stable (cacheable) prefix: system instructions + stable context
    stable_prefix: str
    # Dynamic suffix: query-specific ranked context
    dynamic_suffix: str

    task_type: TaskType
    source_type: SourceType

    raw_tokens: int
    optimized_tokens: int
    compression_ratio: float

    entities: ExtractedEntities
    id_map: dict[str, str]   # placeholder → original (for traceability)
    evidence_items: list[EvidenceItem] = field(default_factory=list)
    answerability: AnswerabilityResult | None = None

    warnings: list[str] = field(default_factory=list)
    stage_notes: list[str] = field(default_factory=list)
    duration_ms: float = 0.0


class ContextOptimizer:
    def __init__(self, max_context_tokens: int = 100_000, top_k_chunks: int = 20) -> None:
        self._max_tokens = max_context_tokens
        self._top_k = top_k_chunks

    def optimize(
        self,
        query: str,
        context: str,
        task: TaskType = TaskType.general,
        source_type: SourceType = SourceType.auto,
        token_budget: int | None = None,
        expansion_rounds: int = 0,
    ) -> OptimizationResult:
        start = time.perf_counter()
        notes: list[str] = []
        warnings: list[str] = []

        raw_tokens = estimate_tokens(context)

        # Step 1: Auto-classify if needed
        if task == TaskType.general:
            task = classify_task(query, context)
            notes.append(f"Auto-classified task: {task.value}")

        if source_type == SourceType.auto:
            source_type = classify_source(context)
            notes.append(f"Auto-detected source type: {source_type.value}")

        # Step 2: Normalize long IDs (before entity extraction for cleaner results)
        normalized_context, id_map = normalize_long_ids(context)
        if id_map:
            notes.append(f"Normalized {len(id_map)} long IDs to placeholders")

        # Step 3: Extract entities
        entities = extract_entities(normalized_context)

        # Step 4: Source-specific processing
        processor = get_processor(source_type)
        proc_result = processor.process(normalized_context, query)
        processed_text = proc_result.processed_text
        notes.extend(proc_result.notes)

        proc_tokens = estimate_tokens(processed_text)
        if proc_tokens < raw_tokens:
            notes.append(
                f"Processor reduced tokens: {raw_tokens} → {proc_tokens} "
                f"({(1 - proc_tokens/raw_tokens)*100:.1f}% reduction)"
            )

        # Step 5: Chunk and rank
        effective_budget = token_budget or self._max_tokens
        chunks = split_into_chunks(processed_text, chunk_size=400, overlap=50)
        ranked = rank_chunks(query, chunks, top_k=self._top_k)

        # Step 6: Deduplicate chunks
        unique_chunks = deduplicate_chunks([r.text for r in ranked])

        # Step 7: Apply token budget — trim to fit
        dynamic_suffix = self._trim_to_budget(unique_chunks, effective_budget)

        # Step 8: Build stable prefix
        stable_prefix = self._build_stable_prefix(task, source_type, entities)

        # Step 9: Full optimized context
        optimized_context = f"{stable_prefix}\n\n{dynamic_suffix}".strip()
        optimized_tokens = estimate_tokens(optimized_context)

        # Step 10: Answerability check
        answerability = check_answerability(query, optimized_context)
        if not answerability.answerable and expansion_rounds > 0:
            # Expand: include more of the original context
            warnings.append(
                f"Low answerability ({answerability.confidence:.2f}). "
                f"Expanding context."
            )
            expanded = expand_context_hint(answerability, optimized_context)
            optimized_context = expanded
            optimized_tokens = estimate_tokens(optimized_context)
            dynamic_suffix = expanded  # Update suffix too

        # Build evidence
        evidence_items = list(proc_result.evidence_items)
        ranked_evidence = chunks_to_evidence(ranked[:10])
        # Merge, deduplicate by chunk_id
        seen_ids: set[str] = {e.chunk_id for e in evidence_items}
        for e in ranked_evidence:
            if e.chunk_id not in seen_ids:
                evidence_items.append(e)
                seen_ids.add(e.chunk_id)

        compression_ratio = round(optimized_tokens / max(raw_tokens, 1), 4)

        duration_ms = (time.perf_counter() - start) * 1000

        return OptimizationResult(
            optimized_context=optimized_context,
            stable_prefix=stable_prefix,
            dynamic_suffix=dynamic_suffix,
            task_type=task,
            source_type=source_type,
            raw_tokens=raw_tokens,
            optimized_tokens=optimized_tokens,
            compression_ratio=compression_ratio,
            entities=entities,
            id_map=id_map,
            evidence_items=evidence_items[:10],
            answerability=answerability,
            warnings=warnings,
            stage_notes=notes,
            duration_ms=duration_ms,
        )

    def _build_stable_prefix(
        self, task: TaskType, source_type: SourceType, entities: ExtractedEntities
    ) -> str:
        """
        Build the cacheable stable prefix.
        Contains task context, entity summary, and structural framing.
        This is consistent for similar (task, source) pairs → high cache hit rate.
        """
        parts = [f"[Context Type: {source_type.value.upper()} | Task: {task.value.upper()}]"]

        # Entity summary
        entity_parts: list[str] = []
        if entities.exception_types:
            entity_parts.append(f"Exceptions: {', '.join(entities.exception_types[:5])}")
        if entities.error_codes:
            entity_parts.append(f"Error codes: {', '.join(entities.error_codes[:5])}")
        if entities.function_names:
            entity_parts.append(f"Functions: {', '.join(entities.function_names[:5])}")
        if entities.user_ids:
            entity_parts.append(f"User IDs: {', '.join(entities.user_ids[:3])}")
        if entities.file_paths:
            entity_parts.append(f"Files: {', '.join(entities.file_paths[:5])}")
        if entities.http_methods:
            entity_parts.append(f"HTTP methods: {', '.join(entities.http_methods[:5])}")

        if entity_parts:
            parts.append("Key entities: " + " | ".join(entity_parts))

        return "\n".join(parts)

    def _trim_to_budget(self, chunks: list[str], budget_tokens: int) -> str:
        """
        Build dynamic suffix from ranked chunks, stopping when token budget is reached.
        """
        used = 0
        kept: list[str] = []
        for chunk in chunks:
            chunk_tokens = estimate_tokens(chunk)
            if used + chunk_tokens > budget_tokens:
                if not kept:
                    # Always include at least one chunk
                    kept.append(chunk[:budget_tokens * 4])  # rough char truncation
                break
            kept.append(chunk)
            used += chunk_tokens
        return "\n\n---\n\n".join(kept)
