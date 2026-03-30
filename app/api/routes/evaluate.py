"""POST /v1/evaluate — evaluate answerability and answer quality."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.context.answerability import check_answerability
from app.models.request import EvaluateRequest
from app.models.response import EvaluateResponse

logger = logging.getLogger(__name__)
router = APIRouter()


def _simple_faithfulness(answer: str, context: str) -> float:
    """
    Lightweight faithfulness check: fraction of answer sentences that
    have at least one 4+ char term found in the context.
    """
    sentences = [s.strip() for s in answer.split(".") if len(s.strip()) > 10]
    if not sentences:
        return 0.5
    ctx_lower = context.lower()
    faithful = 0
    for sent in sentences:
        terms = [t for t in sent.lower().split() if len(t) > 4]
        if any(t in ctx_lower for t in terms):
            faithful += 1
    return round(faithful / len(sentences), 4)


def _completeness(answer: str, query: str) -> float:
    """Fraction of query key terms present in the answer."""
    terms = [t for t in query.lower().split() if len(t) > 3]
    if not terms:
        return 0.7
    ans_lower = answer.lower()
    matched = sum(1 for t in terms if t in ans_lower)
    return round(matched / len(terms), 4)


@router.post(
    "/evaluate",
    response_model=EvaluateResponse,
    summary="Evaluate answerability and answer quality",
    description=(
        "Scores the context–query–answer triple on three axes: "
        "relevance (does context contain evidence?), "
        "faithfulness (is the answer grounded in context?), "
        "completeness (does the answer address the query?)."
    ),
)
async def evaluate(body: EvaluateRequest) -> EvaluateResponse:
    try:
        ans_result = check_answerability(body.query, body.context)
        faithfulness = _simple_faithfulness(body.answer, body.context)
        completeness = _completeness(body.answer, body.query)
        overall = round(
            ans_result.score * 0.4 + faithfulness * 0.35 + completeness * 0.25, 4
        )
        warnings: list[str] = []
        if not ans_result.is_sufficient:
            warnings.append(
                f"Context may be insufficient: {ans_result.reasoning}"
            )
        return EvaluateResponse(
            relevance_score=ans_result.score,
            faithfulness_score=faithfulness,
            completeness_score=completeness,
            overall_score=overall,
            reasoning=ans_result.reasoning,
            warnings=warnings,
        )
    except Exception as exc:
        logger.exception("Error in /evaluate")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
