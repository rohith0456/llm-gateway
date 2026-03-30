"""Context Optimization Engine — orchestrates classify → process → budget → answerability."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from app.config import get_settings
from app.context.answerability import AnswerabilityResult, check_answerability
from app.context.budget import compute_budget, split_stable_dynamic
from app.context.classifier import classify_source, classify_task
from app.context.processors import get_processor
from app.context.processors.base import ProcessorResult
from app.models.request import CompletionRequest, SourceType, TaskType
from app.models.response import EvidenceItem, TokenMetrics

logger = logging.getLogger(__name__)
settings = get_settings()

_CHARS_PER_TOKEN = 4.0


@dataclass
class OptimizationResult:
    optimized_context: str
    stable_prefix: str
    dynamic_suffix: str
    task_type: TaskType
    source_type: SourceType
    token_metrics: TokenMetrics
    evidence_map: list[EvidenceItem]
    answerability: AnswerabilityResult
    warnings: list[str] = field(default_factory=list)
    process_ms: float = 0.0
    optimize_ms: float = 0.0
    answerability_ms: float = 0.0


class ContextOptimizationEngine:
    def __init__(self) -> None:
        self._settings = get_settings()

    def _estimate_tokens(self, text: str) -> int:
        return max(1, int(len(text) / _CHARS_PER_TOKEN))

    def optimize(
        self,
        request: CompletionRequest,
        max_provider_ctx: int = 100_000,
    ) -> OptimizationResult:
        t_start = time.monotonic()

        raw_tokens = self._estimate_tokens(request.context)
        query_tokens = self._estimate_tokens(request.query)

        # 1. Classify
        task_type = classify_task(request.query, request.task)
        source_type = classify_source(request.context, request.source_type)

        # 2. Compute budget
        budget = compute_budget(
            requested=request.token_budget,
            query_tokens=query_tokens,
            max_provider_ctx=max_provider_ctx,
        )

        # 3. Process source
        t_proc = time.monotonic()
        processor = get_processor(source_type)
        result: ProcessorResult = processor.process(
            content=request.context,
            query=request.query,
            budget=budget,
        )
        process_ms = (time.monotonic() - t_proc) * 1000

        # 4. Build optimized context from ranked chunks
        t_opt = time.monotonic()
        optimized = result.to_context_string(budget)
        optimize_ms = (time.monotonic() - t_opt) * 1000

        optimized_tokens = self._estimate_tokens(optimized)

        # 5. Answerability check
        t_ans = time.monotonic()
        answerability = check_answerability(
            query=request.query,
            context=optimized,
            threshold=self._settings.answerability_threshold,
        )
        answerability_ms = (time.monotonic() - t_ans) * 1000

        # 6. Expand context if answerability is too low
        expansion_round = 0
        warnings = list(result.warnings)
        while (
            not answerability.is_sufficient
            and expansion_round < self._settings.max_expansion_rounds
        ):
            expansion_round += 1
            new_budget = min(budget * (1 + expansion_round * 0.5), max_provider_ctx - query_tokens - 1024)
            expanded = result.to_context_string(int(new_budget))
            answerability = check_answerability(request.query, expanded)
            if answerability.is_sufficient or len(expanded) > len(optimized):
                optimized = expanded
                optimized_tokens = self._estimate_tokens(optimized)
                warnings.append(
                    f"Context expanded (round {expansion_round}) to improve answerability: {answerability.score:.2f}"
                )
                break

        if not answerability.is_sufficient:
            warnings.append(
                f"Answerability score {answerability.score:.2f} below threshold "
                f"{self._settings.answerability_threshold}. Answer may be incomplete."
            )

        # 7. Stable / dynamic split
        stable_prefix, dynamic_suffix = split_stable_dynamic(optimized)

        # 8. Build metrics
        metrics = TokenMetrics(
            raw_tokens=raw_tokens,
            optimized_tokens=optimized_tokens,
        )
        metrics.compute_ratio()

        # 9. Evidence map
        evidence = [
            EvidenceItem(
                chunk_id=chunk.chunk_id,
                source=chunk.source_label,
                relevance_score=chunk.relevance_score,
                excerpt=chunk.content[:120],
            )
            for chunk in sorted(result.chunks, key=lambda c: -c.relevance_score)[:10]
        ]

        return OptimizationResult(
            optimized_context=optimized,
            stable_prefix=stable_prefix,
            dynamic_suffix=dynamic_suffix,
            task_type=task_type,
            source_type=source_type,
            token_metrics=metrics,
            evidence_map=evidence,
            answerability=answerability,
            warnings=warnings,
            process_ms=process_ms,
            optimize_ms=optimize_ms,
            answerability_ms=answerability_ms,
        )
