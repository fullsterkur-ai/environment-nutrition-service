"""
app/api/v1/router.py

Aggregation router for API v1 endpoints.
"""

from fastapi import APIRouter
from app.api.v1.endpoints.environment import router as environment_router
from app.api.v1.endpoints.recommendations import router as recommendations_router
from app.api.v1.endpoints.rpe import router as rpe_router
from app.api.v1.endpoints.teqs import router as teqs_router
from app.api.v1.endpoints.timing import router as timing_router

api_v1_router = APIRouter()
api_v1_router.include_router(teqs_router)
api_v1_router.include_router(rpe_router)
api_v1_router.include_router(environment_router)
api_v1_router.include_router(timing_router)
api_v1_router.include_router(recommendations_router)
