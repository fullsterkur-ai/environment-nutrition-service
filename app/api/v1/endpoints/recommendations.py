"""
app/api/v1/endpoints/recommendations.py

REST endpoint for actionable, adaptive Before/During/After nutrition &
hydration recommendations and consumption feedback.
"""

from fastapi import APIRouter

from app.schemas.recommendations import (
    RecommendationPlanRequest,
    RecommendationPlanResponse,
)
from app.services.recommendation_service import RecommendationService

router = APIRouter(prefix="/recommendations", tags=["Nutrition & Hydration Recommendations"])
_service = RecommendationService()


@router.post("/plan", response_model=RecommendationPlanResponse)
async def evaluate_recommendation_plan(
    payload: RecommendationPlanRequest,
) -> RecommendationPlanResponse:
    return _service.evaluate_plan(payload)
