"""
Orchestration engine — executes the full 15-stage pipeline.

Stages:
 1. Validate request
 2. Classify task + source type
 3. Estimate raw token count
 4. Apply policy (blocked content, allowlist)
 5. PII redaction
 6. Source-specific processing (dedup, collapse, extract)
 7. Entity extraction
 8. Relevance ranking
 9. Build context pack (stable prefix + dynamic suffix)
10. Answerability check
11. Expand context if needed (up to N rounds)
12. Route to provider + model
13. Check LLM response cache
14. Call LLM provider
15. Return answer + full metrics + audit log
"""

from __future__ import annotations

import time
from uuid import UUID

from app.api.schemas import (
    CompleteRequest,
    CompleteResponse,
    CostPreference,
    EvaluateRequest,
    EvaluateResponse,
    LatencyMode,
    OptimizeRequest,
    OptimizeResponse,
    SensitivityLevel,
    SourceType,
    TaskType,
    TokenMetrics,
)
from app.cache.redis_cache import RedisCache
from app.config import get_settings
from app.context.classifier import classify_source, classify_task
from app.context.optimizer import ContextOptimizer
from app.context.token_estimator import compute_token_budget, estimate_tokens
from app.observability.logging_config import get_logger
from app.observability.metrics import get_metrics, record_prometheus_metrics
from app.observability.telemetry import add_span_event, trace_span
from app.orchestration.pipeline_context import PipelineContext
from app.policy.audit import schedule_audit_log
from app.policy.engine import PolicyEngine
from app.providers import get_provider, get_provider_registry
from app.providers.base import LLMMessage, LLMRequest, LLMResponse, ProviderError
from app.routing.cost_estimator import estimate_cost_usd
from app.routing.engine import RoutingEngine

logger = get_logger(__name__)


class OrchestrationEngine:
    def __init__(self, cache: RedisCache) -> None:
        self._cache = cache
        self._settings = get_settings()
        self._policy = PolicyEngine()
        self._router = RoutingEngine()
        self._optimizer = ContextOptimizer(
            max_context_tokens=self._settings.max_context_tokens,
            top_k_chunks=self._settings.relevance_top_k_chunks,
        )

    # ── Public API ────────────────────────────────────────────────────────────

    async def complete(self, request: CompleteRequest) -> CompleteResponse:
        ctx = self._build_pipeline_context(request)

        with trace_span("llm_gateway.complete", {"request_id": str(request.request_id)}):
            await self._run_pipeline(ctx)

        return self._build_complete_response(ctx)

    async def optimize_only(self, request: OptimizeRequest) -> OptimizeResponse:
        """Run optimization stages only — no LLM call."""
        task = classify_task(request.query, request.context)
        source = (
            request.source_type
            if request.source_type != SourceType.auto
            else classify_source(request.context)
        )

        # Policy check
        policy_decision = self._policy.enforce(
            query=request.query,
            context=request.context,
            tenant_id=request.tenant_id,
            provider="none",
            raw_tokens=estimate_tokens(request.context),
        )

        # Run optimizer
        budget = compute_token_budget(
            max_context=self._settings.max_context_tokens,
            max_output_tokens=2048,
        )
        opt_result = self._optimizer.optimize(
            query=policy_decision.query,
            context=policy_decision.context,
            task=task,
            source_type=source,
            token_budget=budget,
        )

        token_metrics = TokenMetrics(
            raw_tokens=opt_result.raw_tokens,
            optimized_tokens=opt_result.optimized_tokens,
        )

        return OptimizeResponse(
            request_id=request.request_id,
            optimized_context=opt_result.optimized_context,
            stable_prefix=opt_result.stable_prefix,
            dynamic_suffix=opt_result.dynamic_suffix,
            token_metrics=token_metrics,
            evidence_map=opt_result.evidence_items,
            detected_task=opt_result.task_type,
            detected_source=opt_result.source_type,
            warnings=opt_result.warnings + policy_decision.warnings,
            redacted_fields=policy_decision.redacted_fields,
        )

    async def evaluate(self, request: EvaluateRequest) -> EvaluateResponse:
        """Run answerability check only."""
        from app.context.answerability import check_answerability
        result = check_answerability(request.query, request.context)
        return EvaluateResponse(
            request_id=request.request_id,
            answerable=result.answerable,
            confidence=result.confidence,
            missing_entities=result.missing_entities,
            coverage_score=result.coverage_score,
            recommendation=result.recommendation,
        )

    # ── Pipeline stages ───────────────────────────────────────────────────────

    async def _run_pipeline(self, ctx: PipelineContext) -> None:
        try:
            # Stage 1-2: Validate + classify (done in context build)
            ctx.start_stage("classify")
            if ctx.task == TaskType.general:
                ctx.task = classify_task(ctx.query, ctx.context)
            if ctx.source_type == SourceType.auto:
                ctx.source_type = classify_source(ctx.context)
            ctx.end_stage("classify", notes=f"{ctx.task.value}/{ctx.source_type.value}")

            # Stage 3: Token estimate
            ctx.start_stage("token_estimate")
            ctx.raw_tokens = estimate_tokens(ctx.context)
            ctx.end_stage("token_estimate", tokens_in=ctx.raw_tokens)

            # Stage 4-5: Policy check + redaction
            ctx.start_stage("policy")
            policy_decision = self._policy.enforce(
                query=ctx.query,
                context=ctx.context,
                tenant_id=ctx.tenant_id,
                provider=ctx.preferred_provider or self._settings.default_provider,
                raw_tokens=ctx.raw_tokens,
            )
            if not policy_decision.allowed:
                ctx.error = f"Policy violation: {'; '.join(policy_decision.violations)}"
                ctx.warnings.extend(policy_decision.violations)
                ctx.end_stage("policy", notes="BLOCKED")
                raise ValueError(ctx.error)

            ctx.redacted_query = policy_decision.query
            ctx.redacted_context = policy_decision.context
            ctx.redacted_fields = policy_decision.redacted_fields
            ctx.warnings.extend(policy_decision.warnings)
            ctx.end_stage("policy", notes=f"redacted={ctx.redacted_fields}")

            # Stage 6-9: Context optimization
            ctx.start_stage("optimize")
            budget = compute_token_budget(
                max_context=self._settings.max_context_tokens,
                max_output_tokens=ctx.max_tokens,
            )
            opt_result = self._optimizer.optimize(
                query=ctx.redacted_query,
                context=ctx.redacted_context,
                task=ctx.task,
                source_type=ctx.source_type,
                token_budget=budget,
                expansion_rounds=self._settings.max_expansion_rounds,
            )
            ctx.optimized_context = opt_result.optimized_context
            ctx.stable_prefix = opt_result.stable_prefix
            ctx.dynamic_suffix = opt_result.dynamic_suffix
            ctx.optimized_tokens = opt_result.optimized_tokens
            ctx.evidence_items = opt_result.evidence_items
            ctx.warnings.extend(opt_result.warnings)
            if opt_result.answerability:
                ctx.answerability = opt_result.answerability
                ctx.confidence = opt_result.answerability.confidence
            ctx.end_stage(
                "optimize",
                tokens_in=ctx.raw_tokens,
                tokens_out=ctx.optimized_tokens,
                notes=f"ratio={opt_result.compression_ratio:.2f}",
            )

            # Stage 10: Route
            ctx.start_stage("route")
            routing = self._router.route(
                task=ctx.task,
                token_count=ctx.optimized_tokens,
                sensitivity=ctx.sensitivity,
                latency_mode=ctx.latency_mode,
                cost_preference=ctx.cost_preference,
                preferred_provider=ctx.preferred_provider,
                preferred_model=ctx.preferred_model,
                answerability_confidence=ctx.confidence,
            )
            ctx.provider = routing.provider
            ctx.model = routing.model
            ctx.routing_reason = routing.reason
            ctx.fallback_used = routing.fallback_used
            ctx.fallback_reason = routing.fallback_reason
            ctx.end_stage("route", notes=f"{routing.provider}/{routing.model}")

            # Stage 11: Cache lookup
            ctx.start_stage("cache_check")
            cached = None
            if self._settings.cache_enabled and ctx.temperature < 0.01:
                # Only cache deterministic (temp≈0) requests
                cached = await self._cache.get_llm_response(
                    provider=ctx.provider,
                    model=ctx.model,
                    stable_prefix=ctx.stable_prefix,
                    dynamic_suffix=ctx.dynamic_suffix,
                    temperature=ctx.temperature,
                )
            if cached:
                ctx.cache_hit = True
                ctx.answer = cached["content"]
                ctx.output_tokens = cached.get("output_tokens", 0)
                ctx.cost_usd = 0.0
                ctx.end_stage("cache_check", notes="HIT")
            else:
                ctx.end_stage("cache_check", notes="MISS")

                # Stage 12-13: LLM call
                llm_response = await self._call_provider(ctx)

                ctx.answer = llm_response.content
                ctx.output_tokens = llm_response.output_tokens
                ctx.cost_usd = estimate_cost_usd(
                    model=ctx.model,
                    input_tokens=ctx.optimized_tokens,
                    output_tokens=ctx.output_tokens,
                )

                # Cache if deterministic
                if self._settings.cache_enabled and ctx.temperature < 0.01:
                    await self._cache.set_llm_response(
                        provider=ctx.provider,
                        model=ctx.model,
                        stable_prefix=ctx.stable_prefix,
                        dynamic_suffix=ctx.dynamic_suffix,
                        temperature=ctx.temperature,
                        response={
                            "content": ctx.answer,
                            "output_tokens": ctx.output_tokens,
                        },
                    )

        except ValueError as exc:
            ctx.error = str(exc)
            ctx.answer = ""
            logger.warning("pipeline_blocked", request_id=str(ctx.request_id), error=str(exc))

        except ProviderError as exc:
            ctx.error = str(exc)
            ctx.answer = ""
            logger.error(
                "provider_error",
                request_id=str(ctx.request_id),
                provider=exc.provider,
                error=str(exc),
            )

        except Exception as exc:
            ctx.error = str(exc)
            ctx.answer = ""
            logger.exception(
                "pipeline_error",
                request_id=str(ctx.request_id),
                error=str(exc),
            )

        finally:
            # Stage 15: Metrics + audit (fire and forget)
            self._record_metrics(ctx)
            if self._settings.audit_log_enabled:
                schedule_audit_log(
                    request_id=ctx.request_id,
                    tenant_id=ctx.tenant_id,
                    task=ctx.task.value,
                    source_type=ctx.source_type.value,
                    provider=ctx.provider or "none",
                    model=ctx.model or "none",
                    input_tokens=ctx.optimized_tokens,
                    output_tokens=ctx.output_tokens,
                    latency_ms=ctx.total_latency_ms,
                    cost_usd=ctx.cost_usd,
                    fallback_used=ctx.fallback_used,
                    redacted_fields=ctx.redacted_fields,
                    warnings=ctx.warnings,
                    confidence=ctx.confidence,
                    compression_ratio=(
                        ctx.optimized_tokens / max(ctx.raw_tokens, 1)
                    ),
                    error=ctx.error,
                )

    async def _call_provider(self, ctx: PipelineContext) -> LLMResponse:
        """Call the LLM provider, with one fallback attempt."""
        ctx.start_stage("llm_call")

        messages = [
            LLMMessage(role="user", content=f"{ctx.optimized_context}\n\n{ctx.redacted_query}"),
        ]

        llm_request = LLMRequest(
            messages=messages,
            model=ctx.model,
            temperature=ctx.temperature,
            max_tokens=ctx.max_tokens,
            system_prompt=ctx.system_prompt,
        )

        try:
            provider = get_provider(ctx.provider)
            response = await provider.send_request(llm_request)
            ctx.end_stage(
                "llm_call",
                tokens_in=response.input_tokens,
                tokens_out=response.output_tokens,
                notes=f"finish={response.finish_reason}",
            )
            return response

        except ProviderError as exc:
            if not exc.retryable:
                ctx.end_stage("llm_call", notes=f"ERROR: {exc}")
                raise

            # One fallback attempt
            ctx.warnings.append(f"Primary provider failed ({exc.provider}), trying fallback")
            logger.warning("provider_fallback", from_provider=ctx.provider, error=str(exc))

            from app.routing.strategies import route_fallback
            fallback = route_fallback(ctx.provider)
            ctx.provider = fallback.provider
            ctx.model = fallback.model
            ctx.fallback_used = True
            ctx.fallback_reason = str(exc)

            llm_request.model = ctx.model
            fallback_provider = get_provider(ctx.provider)
            response = await fallback_provider.send_request(llm_request)
            ctx.end_stage(
                "llm_call",
                tokens_in=response.input_tokens,
                tokens_out=response.output_tokens,
                notes=f"FALLBACK finish={response.finish_reason}",
            )
            return response

    def _record_metrics(self, ctx: PipelineContext) -> None:
        metrics = get_metrics()
        success = ctx.error is None and bool(ctx.answer)
        metrics.record_request(
            success=success,
            provider=ctx.provider or "none",
            task=ctx.task.value,
            raw_tokens=ctx.raw_tokens,
            optimized_tokens=ctx.optimized_tokens,
            cost_usd=ctx.cost_usd,
            latency_ms=ctx.total_latency_ms,
            cache_hit=ctx.cache_hit,
            fallback_used=ctx.fallback_used,
        )
        record_prometheus_metrics(
            provider=ctx.provider or "none",
            model=ctx.model or "none",
            task=ctx.task.value,
            status="success" if success else "error",
            latency_ms=ctx.total_latency_ms,
            raw_tokens=ctx.raw_tokens,
            optimized_tokens=ctx.optimized_tokens,
            output_tokens=ctx.output_tokens,
            cost_usd=ctx.cost_usd,
            cache_hit=ctx.cache_hit,
        )

    def _build_pipeline_context(self, request: CompleteRequest) -> PipelineContext:
        return PipelineContext(
            request_id=request.request_id,
            tenant_id=request.tenant_id,
            task=request.task,
            source_type=request.source_type,
            query=request.query,
            context=request.context,
            system_prompt=request.system_prompt,
            latency_mode=request.latency_mode,
            sensitivity=request.sensitivity,
            cost_preference=request.cost_preference,
            preferred_provider=request.preferred_provider,
            preferred_model=request.preferred_model,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )

    def _build_complete_response(self, ctx: PipelineContext) -> CompleteResponse:
        if ctx.error and not ctx.answer:
            from fastapi import HTTPException
            raise HTTPException(
                status_code=422 if "Policy violation" in (ctx.error or "") else 502,
                detail=ctx.error,
            )

        return CompleteResponse(
            request_id=ctx.request_id,
            answer=ctx.answer,
            confidence=ctx.confidence,
            fallback_used=ctx.fallback_used,
            routing=ctx.build_routing_decision(),
            token_metrics=ctx.build_token_metrics(),
            evidence_map=ctx.evidence_items,
            pipeline_stages=ctx.stage_timings,
            warnings=ctx.warnings,
            redacted_fields=ctx.redacted_fields,
        )
