from fastapi import APIRouter

from app.api.routes.complete import router as complete_router
from app.api.routes.evaluate import router as evaluate_router
from app.api.routes.health import router as health_router
from app.api.routes.metrics import router as metrics_router
from app.api.routes.optimize import router as optimize_router

api_router = APIRouter()
api_router.include_router(complete_router, tags=["completion"])
api_router.include_router(optimize_router, tags=["optimization"])
api_router.include_router(evaluate_router, tags=["evaluation"])
api_router.include_router(health_router, tags=["ops"])
api_router.include_router(metrics_router, tags=["ops"])

__all__ = ["api_router"]
