"""POST /v1/complete — main LLM completion endpoint."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.models.request import CompletionRequest
from app.models.response import CompletionResponse
from app.orchestration.pipeline import get_pipeline

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/complete",
    response_model=CompletionResponse,
    summary="Optimized LLM completion",
    description=(
        "Runs the full pipeline: validate → classify → policy → optimize "
        "→ route → call provider → return answer with metrics and trace."
    ),
)
async def complete(body: CompletionRequest) -> CompletionResponse:
    pipeline = get_pipeline()
    try:
        return await pipeline.execute(body)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.exception("Unhandled error in /complete")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal error: {exc}",
        )
