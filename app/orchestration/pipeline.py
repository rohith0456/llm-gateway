"""Core request pipeline — coordinates all engines and providers."""
from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid

from app.config import get_settings
from app.context.engine import ContextOptimizationEngine
from app.models.request import CompletionRequest
from app.models.response import CompletionResponse, StageLatency, TokenMetrics
from app.observability.metrics import get_metrics_store
from app.observability.tracing import new_trace_id, span
from app.policy.engine import PolicyEngine
from app.providers import get_provider
from app.providers.base import ProviderRequest
from app.routing.engine import RoutingEngine

logger = logging.getLogger(__name__)
settings = get_settings()

_SYSTEM_PROMPT = (
    "You are an expert assistant embedded in an enterprise LLM gateway. "
    "Answer precisely based on the provided context. "
    "If the context is insufficient, say so clearly. "
    "Cite evidence from the context where possible."
)


class GatewayPipeline:
    def __init__(self) -> None:
        self._context_engine = ContextOptimizationEngine()
        self._routing_engine = RoutingEngine()
        self._policy_engine = PolicyEngine()
        self._metrics = get_metrics_store()

    async def _get_cache(self, key: str):
        try:
            from app.db.session import get_redis
            redis = await get_redis()
            val = await redis.get(f"cache:{key}")
            return json.loads(val) if val else None
        except Exception:
            return None

    async def _set_cache(self, key: str, data: dict, ttl: int) -> None:
        try:
            from app.db.session import get_redis
            redis = await get_redis()
            await redis.setex(f"cache:{key}", ttl, json.dumps(data))
        except Exception:
            pass

    async def _write_audit(
        self,
        request_id: str,
        trace_id: str,
        req: CompletionRequest,
        resp: CompletionResponse,
    ) -> None:
        try:
            from app.db.models import AuditLog
            from app.db.session import get_db_session
            async with get_db_session() as session:
                log = AuditLog(
                    request_id=request_id,
                    trace_id=trace_id,
                    tenant_id=req.tenant_id,
                    task_type=req.task,
                    source_type=req.source_type,
                    provider_used=resp.provider_used,
                    model_used=resp.model_used,
                    raw_tokens=resp.token_metrics.raw_tokens,
                    optimized_tokens=resp.token_metrics.optimized_tokens,
                    prompt_tokens=resp.token_metrics.prompt_tokens,
                    completion_tokens=resp.token_metrics.completion_tokens,
                    compression_ratio=resp.token_metrics.compression_ratio,
                    estimated_cost_usd=resp.token_metrics.estimated_cost_usd,
                    confidence=resp.confidence,
                    fallback_used=resp.fallback_used,
                    latency_total_ms=resp.stage_latency.total_ms,
                    warnings=resp.warnings,
                    redaction_applied=bool(
                        resp.warnings and any("redact" in w.lower() for w in resp.warnings)
                    ),
                    sensitivity=req.sensitivity,
                )
                session.add(log)
        except Exception as exc:
            logger.warning("Audit write failed (non-critical): %s", exc)

    def _cache_key(self, req: CompletionRequest) -> str:
        payload = f"{req.tenant_id}:{req.query}:{req.context[:500]}:{req.task}"
        return hashlib.sha256(payload.encode()).hexdigest()[:32]

    async def execute(self, req: CompletionRequest) -> CompletionResponse:
        t_total = time.monotonic()
        request_id = uuid.uuid4().hex
        trace_id = new_trace_id()
        warnings: list[str] = []

        with span("gateway.execute", trace_id=trace_id):
            # 1. Tenant validation
            if not self._policy_engine.validate_tenant(req.tenant_id):
                raise PermissionError(f"Tenant {req.tenant_id!r} is not allowed")

            # 2. Cache check
            cache_key = self._cache_key(req)
            cached = await self._get_cache(cache_key)
            if cached:
                resp = CompletionResponse(**cached)
                resp.warnings.append("Served from cache")
                self._metrics.record_request(
                    success=True,
                    cache_hit=True,
                    fallback_used=False,
                    compression_ratio=resp.token_metrics.compression_ratio,
                    latency_ms=0,
                    tokens_saved=(
                        resp.token_metrics.raw_tokens - resp.token_metrics.optimized_tokens
                    ),
                    cost_usd=0,
                    provider=resp.provider_used,
                )
                return resp

            # 3. Policy enforcement
            ctx_policy = self._policy_engine.enforce(
                req.context, req.sensitivity, req.tenant_id
            )
            if ctx_policy.blocked:
                raise ValueError(f"Request blocked by policy: {ctx_policy.block_reason}")
            query_policy = self._policy_engine.enforce(
                req.query, req.sensitivity, req.tenant_id
            )
            if query_policy.blocked:
                raise ValueError(f"Query blocked by policy: {query_policy.block_reason}")
            warnings.extend(ctx_policy.warnings)
            warnings.extend(query_policy.warnings)

            safe_req = req.model_copy(
                update={"context": ctx_policy.text, "query": query_policy.text}
            )

            # 4. Context optimization
            t_classify = time.monotonic()
            optimization = self._context_engine.optimize(safe_req)
            classify_ms = (time.monotonic() - t_classify) * 1000
            warnings.extend(optimization.warnings)

            # 5. Routing
            t_route = time.monotonic()
            decision = self._routing_engine.route(
                task_type=optimization.task_type,
                token_count=optimization.token_metrics.optimized_tokens,
                sensitivity=req.sensitivity,
                latency_mode=req.latency_mode,
                answerability_score=optimization.answerability.score,
                preferred_provider=req.preferred_provider,
            )
            routing_ms = (time.monotonic() - t_route) * 1000
            logger.info(
                "req=%s provider=%s model=%s reason=%s",
                request_id[:8],
                decision.provider,
                decision.model,
                decision.reasoning,
            )

            # 6. Provider call with fallback
            provider = get_provider(decision.provider)
            ctx_block = (
                f"Context:\n{optimization.optimized_context}\n\nQuestion: {safe_req.query}"
            )
            provider_request = ProviderRequest(
                model=decision.model,
                system_prompt=_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": ctx_block}],
                max_tokens=min(
                    2048,
                    settings.max_token_budget - optimization.token_metrics.optimized_tokens,
                ),
                temperature=0.2 if req.task in ("debug", "code") else 0.4,
            )

            fallback_used = False
            t_provider = time.monotonic()
            try:
                provider_resp = await provider.send_request(provider_request)
            except Exception as exc:
                logger.warning(
                    "Primary provider %s failed: %s — falling back", decision.provider, exc
                )
                warnings.append(
                    f"Primary provider {decision.provider} failed; using fallback"
                )
                fallback_used = True
                fallback_prov = get_provider(settings.fallback_provider)
                provider_request.model = (
                    settings.openai_default_model
                    if settings.fallback_provider == "openai"
                    else settings.anthropic_default_model
                )
                provider_resp = await fallback_prov.send_request(provider_request)
            provider_ms = (time.monotonic() - t_provider) * 1000

            # 7. Assemble response
            token_metrics = optimization.token_metrics
            token_metrics.prompt_tokens = provider_resp.input_tokens
            token_metrics.completion_tokens = provider_resp.output_tokens
            token_metrics.estimated_cost_usd = provider.estimate_cost(
                provider_resp.input_tokens, provider_resp.output_tokens
            )

            total_ms = (time.monotonic() - t_total) * 1000

            stage_latency = StageLatency(
                classify_ms=round(classify_ms, 2),
                process_ms=round(optimization.process_ms, 2),
                optimize_ms=round(optimization.optimize_ms, 2),
                answerability_ms=round(optimization.answerability_ms, 2),
                routing_ms=round(routing_ms, 2),
                provider_ms=round(provider_ms, 2),
                total_ms=round(total_ms, 2),
            )

            response = CompletionResponse(
                answer=provider_resp.content,
                confidence=optimization.answerability.score,
                fallback_used=fallback_used,
                provider_used=provider_resp.provider,
                model_used=provider_resp.model,
                token_metrics=token_metrics,
                evidence_map=optimization.evidence_map,
                stage_latency=stage_latency,
                warnings=warnings,
                trace_id=trace_id,
                request_id=request_id,
            )

            # 8. Cache + Audit (non-blocking best-effort)
            if not fallback_used:
                await self._set_cache(
                    cache_key, response.model_dump(), settings.cache_ttl_seconds
                )
            await self._write_audit(request_id, trace_id, req, response)

            self._metrics.record_request(
                success=True,
                cache_hit=False,
                fallback_used=fallback_used,
                compression_ratio=token_metrics.compression_ratio,
                latency_ms=total_ms,
                tokens_saved=(
                    token_metrics.raw_tokens - token_metrics.optimized_tokens
                ),
                cost_usd=token_metrics.estimated_cost_usd,
                provider=provider_resp.provider,
            )

            return response


_pipeline: GatewayPipeline | None = None


def get_pipeline() -> GatewayPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = GatewayPipeline()
    return _pipeline
