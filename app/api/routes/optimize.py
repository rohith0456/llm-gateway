"""POST /v1/optimize — context optimization without calling an LLM."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.context.engine import ContextOptimizationEngine
from app.models.request import OptimizeRequest
from app.models.response import OptimizeResponse
from app.policy.engine import PolicyEngine

logger = logging.getLogger(__name__)
router = APIRouter()

_engine = ContextOptimizationEngine()
_policy = PolicyEngine()


@router.post(
    "/optimize",
    response_model=OptimizeResponse,
    summary="Compress and optimize context without calling an LLM",
    description=(
        "Applies classification, source-specific processing, deduplication, "
        "relevance ranking, and token budgeting. Returns the compacted context "
        "with evidence map and token metrics — no LLM call is made."
    ),
)
async def optimize(body: OptimizeRequest) -> OptimizeResponse:
    try:
        # Apply policy to context
        policy_result = _policy.enforce(body.context, "medium", body.tenant_id)
        if policy_result.blocked:
            raise ValueError(f"Request blocked by policy: {policy_result.block_reason}")

        from app.models.request import CompletionRequest
        fake_req = CompletionRequest(
            task="summarize",
            source_type=body.source_type,
            query=body.query or "summarize this content",
            context=policy_result.text,
            token_budget=body.token_budget,
            tenant_id=body.tenant_id,
        )
        result = _engine.optimize(fake_req)

        warnings = list(policy_result.warnings) + list(result.warnings)
        return OptimizeResponse(
            optimized_context=result.optimized_context,
            token_metrics=result.token_metrics,
            evidence_map=result.evidence_map,
            warnings=warnings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.exception("Error in /optimize")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
