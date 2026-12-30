"""
app/schemas/recommendations.py

Schemas for the evidence-based, adaptive workout nutrition & hydration
recommendation engine (C4 Final Integration).
"""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator
from datetime import datetime

from app.schemas.timing import (
    EnvironmentType,
    EnvironmentalDataSource,
    PreWorkoutMealCategory,
)


def timestamp(value):
    if value is None:
        return value
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('A timezone is required')
    return parsed.isoformat()


class ScheduledWorkoutInput(BaseModel):
    _timestamp = field_validator('start_time_utc')(timestamp)
    session_id: str = Field(..., min_length=1, max_length=120)
    name: str = Field(default="Strength training", min_length=1, max_length=120)
    workout_type: str = Field(default="Mixed Strength", min_length=1, max_length=120)
    start_time_utc: str = Field(..., description="ISO-8601 UTC start time")
    duration_min: float = Field(default=60.0, gt=0.0, le=360.0)
    planned_intensity_1_10: float = Field(default=7.5, ge=1.0, le=10.0)
    completed: bool = Field(default=False)
    # Server-side pre-session prediction (blinded from athletes during collection).
    # Used only as CONTEXT for recovery-meal priority/timing, never to set doses.
    predicted_session_rpe: Optional[float] = Field(default=None, ge=1.0, le=10.0)
    actual_session_rpe: Optional[float] = Field(default=None, ge=1.0, le=10.0)


class RecordedFoodInput(BaseModel):
    _timestamp = field_validator('time_utc')(timestamp)
    id: str
    name: str
    grams: float = Field(..., gt=0.0, le=5000.0)
    time_utc: str
    carbs_per_100g: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    protein_per_100g: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    fat_per_100g: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    source: Optional[str] = None


class RecordedDrinkInput(BaseModel):
    _timestamp = field_validator('time_utc')(timestamp)
    id: str
    ml: int = Field(..., gt=0, le=5000)
    count: int = Field(default=1, gt=0, le=50)
    drink_type: str = Field(default="Water")
    time_utc: str


class NutrientTargetItem(BaseModel):
    target_id: str
    related_session_ids: List[str] = Field(default_factory=list)
    session_id: str
    phase: Literal["Before", "During", "After"]
    nutrient: Literal["carbs", "protein", "fluid"]
    label: str
    unit: Literal["g", "ml"]
    planned_amount: float
    range_low: float
    range_high: float
    consumed_amount: float
    remaining_amount: float
    status: Literal["pending", "partial", "completed", "suppressed"]
    timing_window_label: str
    window_start_utc: str
    window_end_utc: str
    recommended_fluid_type: Optional[str] = None
    suggested_options: List[str] = Field(default_factory=list)
    action_summary: str
    quantitative_basis: Literal["BODY_WEIGHT_SCALED", "REFERENCE_RANGE"]
    scientific_citation: str


class ConsumptionFeedbackItem(BaseModel):
    feedback_id: str
    rule_id: str
    severity: Literal["info", "warning", "danger"]
    phase: Literal["Before", "During", "After", "General"]
    title: str
    message: str
    triggered_by_entry_id: Optional[str] = None


class HydrationRecommendationSummary(BaseModel):
    primary_fluid_type: str
    electrolyte_considered: bool
    electrolyte_note: str
    ors_guidance_note: str
    pre_workout_ml_range: str
    during_workout_ml_range: str
    post_workout_ml_range: str
    environment_note: str
    confirmed_today_ml: int


class PhaseRecommendationBlock(BaseModel):
    phase: Literal["Before", "During", "After"]
    headline: str
    timing_label: str
    summary: str
    targets: List[NutrientTargetItem]
    qualitative_tips: List[str]


class RecommendationPlanRequest(BaseModel):
    _timestamp = field_validator('now_utc')(timestamp)
    now_utc: Optional[str] = None
    update_reason: Optional[str] = Field(default=None,max_length=120)
    reminder_responses: List[Dict[str,Any]] = Field(default_factory=list)
    body_weight_kg: Optional[float] = Field(default=None, ge=30.0, le=250.0)
    sleep_hours: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    sleep_quality: Optional[str] = None
    mood_1_5: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    environment_type: EnvironmentType = Field(default=EnvironmentType.INDOOR_NON_AC)
    environmental_data_source: EnvironmentalDataSource = Field(
        default=EnvironmentalDataSource.NOT_SPECIFIED
    )
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    last_meal_timing_category: Optional[PreWorkoutMealCategory] = None
    dietary_preferences: Optional[str] = None
    allergies: Optional[str] = None
    disliked_foods: Optional[str] = None
    full_day_nutrition: bool = Field(default=False)
    sessions: List[ScheduledWorkoutInput] = Field(default_factory=list)
    recorded_foods: List[RecordedFoodInput] = Field(default_factory=list)
    recorded_drinks: List[RecordedDrinkInput] = Field(default_factory=list)


class RecommendationPlanResponse(BaseModel):
    active_session_id: Optional[str] = None
    active_session_name: Optional[str] = None
    recommended_active_phase: Literal["Before", "During", "After"] = "Before"
    plan_updated: bool = False
    plan_update_reasons: List[str] = Field(default_factory=list)
    missing_inputs: List[str] = Field(default_factory=list)
    phases: Dict[str, PhaseRecommendationBlock]
    all_targets: List[NutrientTargetItem]
    consumption_feedback: List[ConsumptionFeedbackItem]
    hydration_summary: HydrationRecommendationSummary
    full_day_summary: Optional[Dict[str, Any]] = None
    scientific_metadata: Dict[str, Any]
