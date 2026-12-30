"""
app/services/recommendation_service.py

Evidence-based, context-aware nutrition & hydration recommendation and
adaptive intake-recalculation engine for resistance/strength training.
Component: Environmental Quality & Nutrition Timing Optimizer (C4)

Scientific Literature References (documented in scientific_metadata):
- Kerksick et al. (2017), ISSN Position Stand: Nutrient Timing, JISSN 14:33,
  DOI: 10.1186/s12970-017-0189-4 (routine pre-workout 1-2 g/kg carbs 2-4h prior,
  30-60 g/h intra-workout carbs for sessions >60-75 min, post-workout protein + carbs).
- Thomas, Erdman & Burke (2016), ACSM/AND/DC Position Stand: Nutrition and
  Athletic Performance, Med Sci Sports Exerc 48(3):543-568,
  DOI: 10.1249/MSS.0000000000000852 (gastric comfort <1h prior, pre-exercise
  5-7 ml/kg fluid, post-exercise meal restoration).
- Morton et al. (2018), Protein supplementation & resistance training meta-analysis,
  Br J Sports Med 52(6):376-384, DOI: 10.1136/bjsports-2017-097608
  (0.25-0.40 g/kg per-meal protein distribution; 1.6-2.2 g/kg/day full-day protein).
- Sawka et al. (2007), ACSM Position Stand: Exercise and Fluid Replacement,
  DOI: 10.1249/mss.0b013e31802fa199 (thirst-guided & thermal sweat replacement;
  avoiding routine clinical ORS for standard workouts).
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.recommendations import (
    ConsumptionFeedbackItem,
    HydrationRecommendationSummary,
    NutrientTargetItem,
    PhaseRecommendationBlock,
    RecommendationPlanRequest,
    RecommendationPlanResponse,
    RecordedDrinkInput,
    RecordedFoodInput,
    ScheduledWorkoutInput,
)
from app.schemas.timing import (
    EnvironmentType,
    EnvironmentalDataSource,
    PreWorkoutMealCategory,
)
from app.services.dietary_rules import DietaryRules

PROVISIONAL_HEAT_TEMP_C = 28.0
PROVISIONAL_HIGH_HUMIDITY_PCT = 70.0

# Athletes are based in Sri Lanka (Asia/Colombo, fixed UTC+5:30, no DST).
# "Today" and "same training day" must be evaluated against the local calendar
# day, not the UTC day, otherwise the daily hydration total and multi-session
# detection roll over at 05:30 local time instead of local midnight.
COLOMBO_TZ = timezone(timedelta(hours=5, minutes=30))


def _parse_utc(ts: Optional[str], fallback: Optional[datetime] = None) -> datetime:
    if not ts:
        return fallback or datetime.now(timezone.utc)
    cleaned = ts.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _local_date(dt: datetime):
    """Calendar date in Asia/Colombo local time for day-bucket comparisons."""
    return dt.astimezone(COLOMBO_TZ).date()


def _round_5(val: float) -> float:
    return float(max(5, int(round(val / 5.0) * 5)))


def _round_50(val: float) -> float:
    return float(max(50, int(round(val / 50.0) * 50)))


class RecommendationService:
    """Computes actionable Before/During/After targets, allocates confirmed intake,
    and evaluates post-consumption contextual cautions."""

    @staticmethod
    def _filter_food_options(
        candidates: List[Tuple[str, List[str]]],
        diet: Optional[str],
        allergies: Optional[str],
        dislikes: Optional[str],
    ) -> List[str]:
        rules = DietaryRules.of(diet, allergies, dislikes)
        selected = [label for label, tags in candidates if rules.allows(label, tags)]
        return selected[:4]

    @staticmethod
    def _is_verified_warm(req: RecommendationPlanRequest) -> bool:
        """Never assume outdoor OpenWeather temperature equals indoor gym temperature."""
        if req.temperature_c is None or req.temperature_c < PROVISIONAL_HEAT_TEMP_C:
            return False
        if req.environment_type == EnvironmentType.INDOOR_AC:
            return req.environmental_data_source in (
                EnvironmentalDataSource.MANUAL,
                EnvironmentalDataSource.SENSOR,
            )
        if req.environment_type == EnvironmentType.INDOOR_NON_AC:
            return req.environmental_data_source != EnvironmentalDataSource.OPENWEATHER
        return True

    @staticmethod
    def _infer_meal_category(
        now: datetime,
        session_start: datetime,
        foods: List[RecordedFoodInput],
        explicit: Optional[PreWorkoutMealCategory],
    ) -> Tuple[Optional[PreWorkoutMealCategory], bool]:
        """Auto-derives meal proximity from confirmed food logs when available."""
        # Meal proximity is always measured against the workout start (not "now"),
        # so a meal eaten 5 min ago for a session 90 min away counts as 1-2 h before training.
        ref_time = session_start
        prior_foods = [
            _parse_utc(f.time_utc)
            for f in foods
            if (ref_time - timedelta(hours=8)) <= _parse_utc(f.time_utc) <= ref_time
            and f.grams >= 40
        ]
        if prior_foods:
            latest = max(prior_foods)
            hours_ago = (ref_time - latest).total_seconds() / 3600.0
            if hours_ago < 1.0:
                return PreWorkoutMealCategory.LESS_THAN_1_HOUR, False
            if hours_ago < 2.0:
                return PreWorkoutMealCategory.ONE_TO_TWO_HOURS, False
            if hours_ago <= 4.0:
                return PreWorkoutMealCategory.TWO_TO_FOUR_HOURS, False
            return PreWorkoutMealCategory.MORE_THAN_4_HOURS, False
        if explicit is not None:
            return explicit, False
        return None, True

    def evaluate_plan(self, req: RecommendationPlanRequest) -> RecommendationPlanResponse:
        return self._evaluate_experimental_plan(req)

    def _evaluate_experimental_plan(self, req: RecommendationPlanRequest) -> RecommendationPlanResponse:
        now = _parse_utc(req.now_utc)
        # Only intake at or before "now" counts as consumed. Food/drink dated in the future is
        # a PLAN, never credited as already eaten (§7.2/§7.7). No clock-skew allowance.
        intake_cutoff = now
        bw = req.body_weight_kg
        has_bw = bw is not None and bw >= 30.0
        missing_inputs: List[str] = []
        if not has_bw:
            missing_inputs.append("body_weight_kg")

        sessions: List[ScheduledWorkoutInput] = sorted(
            req.sessions, key=lambda s: _parse_utc(s.start_time_utc)
        )
        if not sessions:
            tips = {
                "Before": "Choose a familiar carbohydrate-containing meal before training.",
                "During": "Keep water available and drink according to thirst.",
                "After": "Include protein and carbohydrate in your next meal.",
            }
            return RecommendationPlanResponse(
                missing_inputs=[*missing_inputs, "workout_schedule"],
                phases={phase: PhaseRecommendationBlock(
                    phase=phase, headline=phase, timing_label="",
                    summary=tip, targets=[], qualitative_tips=[tip],
                ) for phase, tip in tips.items()},
                all_targets=[], consumption_feedback=[],
                hydration_summary=HydrationRecommendationSummary(
                    primary_fluid_type="Water", electrolyte_considered=False,
                    electrolyte_note="", ors_guidance_note="",
                    pre_workout_ml_range="", during_workout_ml_range="",
                    post_workout_ml_range="", environment_note="",
                    confirmed_today_ml=sum(d.ml * d.count for d in req.recorded_drinks if _parse_utc(d.time_utc) <= intake_cutoff and _local_date(_parse_utc(d.time_utc)) == _local_date(now)),
                ), scientific_metadata={"workout_schedule_available": False},
            )
        synthesized_default = False

        same_day_count = sum(
            1
            for s in sessions
            if _local_date(_parse_utc(s.start_time_utc)) == _local_date(now)
        )
        multi_workout_day = same_day_count >= 2
        verified_warm = self._is_verified_warm(req)
        high_humidity = (
            req.humidity_pct is not None
            and req.humidity_pct >= PROVISIONAL_HIGH_HUMIDITY_PCT
        )

        # Select primary active session (currently in progress, upcoming, or most recently finished)
        active_session = sessions[0]
        for s in sessions:
            s_start = _parse_utc(s.start_time_utc)
            s_end = s_start + timedelta(minutes=s.duration_min)
            if not s.completed and s_end + timedelta(hours=2) >= now:
                active_session = s
                break
            active_session = s

        act_start = _parse_utc(active_session.start_time_utc)
        act_end = act_start + timedelta(minutes=active_session.duration_min)

        if active_session.completed or now >= act_end:
            recommended_phase = "After"
        elif now >= act_start:
            recommended_phase = "During"
        else:
            recommended_phase = "Before"

        # Approved session-load formula (Foster session-RPE): Predicted Session RPE x planned
        # duration in MINUTES, in arbitrary units (AU). Recorded as research CONTEXT only; it
        # never changes the evidence-based gram/ml doses (§2, §7.4). Absent prediction -> the
        # rule-based plan is unaffected (safe fallback).
        pred_rpe = active_session.predicted_session_rpe
        predicted_session_load = (
            round(pred_rpe * active_session.duration_min, 1) if pred_rpe is not None else None
        )
        # Recovery-meal emphasis uses the EXISTING planned high-demand rule (duration/intensity),
        # not an unvalidated predicted-load threshold.
        active_high_demand = (
            active_session.duration_min >= 75.0 or active_session.planned_intensity_1_10 >= 8.0
        )

        meal_cat, meal_missing = self._infer_meal_category(
            now, act_start, req.recorded_foods, req.last_meal_timing_category
        )
        if meal_missing and recommended_phase == "Before":
            missing_inputs.append("last_meal_timing")

        # Candidate whole-food lists filtered by athlete dietary preferences
        carb_foods = self._filter_food_options(
            [
                ("White or Red Rice", ["rice", "grain"]),
                ("Banana", ["banana", "fruit"]),
                ("Rolled Oats", ["oats", "gluten"]),
                ("Whole Wheat Bread / Roti", ["wheat", "gluten"]),
                ("Sweet Potato", ["potato"]),
                ("String Hoppers", ["rice"]),
            ],
            req.dietary_preferences,
            req.allergies,
            req.disliked_foods,
        )
        quick_carb_foods = self._filter_food_options(
            [
                ("Banana", ["banana", "fruit"]),
                ("Dates (2–3 pieces)", ["dates", "fruit"]),
                ("White Toast", ["wheat", "gluten"]),
                ("Sports Drink", ["drink"]),
            ],
            req.dietary_preferences,
            req.allergies,
            req.disliked_foods,
        )
        protein_foods = self._filter_food_options(
            [
                ("Chicken Breast", ["meat", "chicken"]),
                ("Boiled Eggs (2–3)", ["egg"]),
                ("Tuna / Grilled Fish", ["fish"]),
                ("Whey Protein Shake", ["milk"]),
                ("Dhal / Chickpeas (Kadala)", ["legume"]),
                ("Greek Yogurt / Curd", ["milk"]),
                ("Soya / Tofu", ["soy"]),
            ],
            req.dietary_preferences,
            req.allergies,
            req.disliked_foods,
        )

        # Evaluate contextual consumption feedback first so heavy recent meals can suppress extra pre-workout solids
        feedback: List[ConsumptionFeedbackItem] = []
        heavy_pre_meal_logged = False

        for food in req.recorded_foods:
            f_time = _parse_utc(food.time_utc)
            if f_time > intake_cutoff:
                continue  # planned/future meal, not yet consumed
            mins_before = (act_start - f_time).total_seconds() / 60.0
            carbs_g = (food.grams * (food.carbs_per_100g or 0.0)) / 100.0
            prot_g = (food.grams * (food.protein_per_100g or 0.0)) / 100.0
            fat_g = (food.grams * (food.fat_per_100g or 0.0)) / 100.0

            if 0 <= mins_before <= 90 and (
                food.grams >= 300 or fat_g >= 18.0 or (carbs_g + prot_g + fat_g) >= 85.0
            ):
                heavy_pre_meal_logged = True
                feedback.append(
                    ConsumptionFeedbackItem(
                        feedback_id=f"heavy-pre-{food.id}",
                        rule_id="RULE_INTAKE_HEAVY_PRE_WORKOUT",
                        severity="warning",
                        phase="Before",
                        title="Large meal close to workout",
                        message=(
                            f"You logged {int(round(food.grams))}g of {food.name} within 90 min of training. "
                            "Skip extra pre-workout food so your stomach feels comfortable during heavy sets, and sip water lightly."
                        ),
                        triggered_by_entry_id=food.id,
                    )
                )

        for drink in req.recorded_drinks:
            d_time = _parse_utc(drink.time_utc)
            total_ml = drink.ml * drink.count
            mins_before = (act_start - d_time).total_seconds() / 60.0
            # The bolus caution claims the drink was already taken, so only a consumed
            # (not future-planned) drink can trigger it. The ORS notice below is purely
            # educational about drink type and fires regardless of timing.
            if d_time <= intake_cutoff and 0 <= mins_before <= 30 and total_ml >= 750:
                feedback.append(
                    ConsumptionFeedbackItem(
                        feedback_id=f"bolus-{drink.id}",
                        rule_id="RULE_INTAKE_LARGE_FLUID_BOLUS",
                        severity="warning",
                        phase="Before",
                        title="Large drink right before lifting",
                        message=(
                            f"You logged {total_ml} ml right before training. Pause large gulps for now and take small sips between sets."
                        ),
                        triggered_by_entry_id=drink.id,
                    )
                )
            if drink.drink_type.upper() == "ORS":
                feedback.append(
                    ConsumptionFeedbackItem(
                        feedback_id=f"ors-{drink.id}",
                        rule_id="RULE_FLUID_ORS_NOTICE",
                        severity="warning",
                        phase="During",
                        title="ORS is for medical dehydration",
                        message=(
                            "Oral rehydration salts (like Jeewani) are meant for illness or clinical dehydration. "
                            "Plain water or a regular sports/electrolyte drink is better suited for gym workouts."
                        ),
                        triggered_by_entry_id=drink.id,
                    )
                )

        if (req.sleep_hours is not None and req.sleep_hours < 6.0) or (
            req.mood_1_5 is not None and req.mood_1_5 <= 2.0
        ):
            feedback.append(
                ConsumptionFeedbackItem(
                    feedback_id="low-readiness-note",
                    rule_id="RULE_RECOVERY_REDUCED",
                    severity="info",
                    phase="Before",
                    title="Low sleep or energy today",
                    message=(
                        "Stick to steady water and familiar carbs today rather than extra caffeine, and take slightly longer rest breaks if weights feel heavy."
                    ),
                )
            )

        # Build targets for EVERY scheduled session so intake is allocated once chronologically across sessions
        all_targets: List[NutrientTargetItem] = []
        basis = "BODY_WEIGHT_SCALED" if has_bw else "REFERENCE_RANGE"
        ref_bw = bw if has_bw else 70.0  # Used ONLY for reference range midpoint when bw is missing

        for idx, s in enumerate(sessions):
            s_start = _parse_utc(s.start_time_utc)
            s_end = s_start + timedelta(minutes=s.duration_min)
            mins_until = (s_start - now).total_seconds() / 60.0
            high_demand = s.duration_min >= 75.0 or s.planned_intensity_1_10 >= 8.0

            # --- BEFORE WORKOUT TARGETS ---
            pre_start = s_start - timedelta(hours=4)
            if meal_cat == PreWorkoutMealCategory.LESS_THAN_1_HOUR or (
                s.session_id == active_session.session_id and heavy_pre_meal_logged
            ):
                pre_carb_low, pre_carb_high, pre_carb_plan = 0.0, 0.0, 0.0
                pre_carb_timing = "Skip extra solids before lifting"
                pre_carb_opts = quick_carb_foods
            elif 0 < mins_until < 60:
                pre_carb_low = _round_5(0.3 * ref_bw) if has_bw else 15.0
                pre_carb_high = _round_5(0.5 * ref_bw) if has_bw else 30.0
                pre_carb_plan = _round_5(0.4 * ref_bw) if has_bw else 25.0
                pre_carb_timing = "30–45 min before workout"
                pre_carb_opts = quick_carb_foods
            elif 60 <= mins_until < 120:
                pre_carb_low = _round_5(0.5 * ref_bw) if has_bw else 35.0
                pre_carb_high = _round_5(1.0 * ref_bw) if has_bw else 65.0
                pre_carb_plan = _round_5(0.75 * ref_bw) if has_bw else 45.0
                pre_carb_timing = "60–90 min before workout"
                pre_carb_opts = carb_foods
            else:
                mult = 1.3 if high_demand else 1.0
                pre_carb_low = _round_5(1.0 * ref_bw) if has_bw else 55.0
                pre_carb_high = _round_5(1.8 * ref_bw) if has_bw else 100.0
                pre_carb_plan = _round_5(mult * ref_bw) if has_bw else (75.0 if high_demand else 60.0)
                pre_carb_timing = "2–3 hours before workout"
                pre_carb_opts = carb_foods

            if pre_carb_plan > 0:
                all_targets.append(
                    NutrientTargetItem(
                        target_id=f"{s.session_id}-pre-carbs",
                        session_id=s.session_id,
                        phase="Before",
                        nutrient="carbs",
                        label="Pre-workout carbs",
                        unit="g",
                        planned_amount=pre_carb_plan,
                        range_low=pre_carb_low,
                        range_high=pre_carb_high,
                        consumed_amount=0.0,
                        remaining_amount=pre_carb_plan,
                        status="pending",
                        timing_window_label=pre_carb_timing,
                        window_start_utc=pre_start.isoformat().replace("+00:00", "Z"),
                        window_end_utc=s_start.isoformat().replace("+00:00", "Z"),
                        suggested_options=pre_carb_opts,
                        action_summary=f"Aim for ~{int(pre_carb_plan)}g ({int(pre_carb_low)}–{int(pre_carb_high)}g) carbs",
                        quantitative_basis=basis,
                        scientific_citation="Kerksick et al., 2017 (ISSN Position Stand, DOI: 10.1186/s12970-017-0189-4)",
                    )
                )

            pre_fluid_low = _round_50(5.0 * ref_bw) if has_bw else 350.0
            pre_fluid_high = _round_50(7.0 * ref_bw) if has_bw else 500.0
            pre_fluid_plan = _round_50((5.5 if not verified_warm else 6.5) * ref_bw) if has_bw else (450.0 if verified_warm else 400.0)
            pre_fluid_plan = min(max(pre_fluid_plan, 300.0), 700.0)
            all_targets.append(
                NutrientTargetItem(
                    target_id=f"{s.session_id}-pre-fluid",
                    session_id=s.session_id,
                    phase="Before",
                    nutrient="fluid",
                    label="Pre-workout water",
                    unit="ml",
                    planned_amount=pre_fluid_plan,
                    range_low=min(pre_fluid_low, pre_fluid_plan),
                    range_high=max(pre_fluid_high, pre_fluid_plan),
                    consumed_amount=0.0,
                    remaining_amount=pre_fluid_plan,
                    status="pending",
                    timing_window_label="In the 2 hours before training",
                    window_start_utc=(s_start - timedelta(hours=2, minutes=30)).isoformat().replace("+00:00", "Z"),
                    window_end_utc=s_start.isoformat().replace("+00:00", "Z"),
                    recommended_fluid_type="Water",
                    suggested_options=["Water (250–500 ml)"],
                    action_summary=f"Sip ~{int(pre_fluid_plan)} ml water before starting",
                    quantitative_basis=basis,
                    scientific_citation="Thomas et al., 2016 (ACSM Position Stand, DOI: 10.1249/MSS.0000000000000852)",
                )
            )

            # --- DURING WORKOUT TARGETS ---
            hours = max(0.5, s.duration_min / 60.0)
            hourly_low = 500.0 if verified_warm else 400.0
            hourly_high = 850.0 if verified_warm else 650.0
            hourly_mid = 650.0 if verified_warm else 500.0
            dur_fluid_low = _round_50(hourly_low * hours)
            dur_fluid_high = _round_50(hourly_high * hours)
            dur_fluid_plan = _round_50(hourly_mid * hours)
            dur_fluid_type = (
                "Water or Electrolyte drink"
                if (verified_warm and s.duration_min >= 60)
                else ("Water or Sports drink" if s.duration_min >= 75 else "Water")
            )
            all_targets.append(
                NutrientTargetItem(
                    target_id=f"{s.session_id}-during-fluid",
                    session_id=s.session_id,
                    phase="During",
                    nutrient="fluid",
                    label="Workout hydration",
                    unit="ml",
                    planned_amount=dur_fluid_plan,
                    range_low=dur_fluid_low,
                    range_high=dur_fluid_high,
                    consumed_amount=0.0,
                    remaining_amount=dur_fluid_plan,
                    status="pending",
                    timing_window_label="Sip steadily between sets",
                    window_start_utc=s_start.isoformat().replace("+00:00", "Z"),
                    window_end_utc=s_end.isoformat().replace("+00:00", "Z"),
                    recommended_fluid_type=dur_fluid_type,
                    suggested_options=[dur_fluid_type],
                    action_summary=f"Sip {int(dur_fluid_low)}–{int(dur_fluid_high)} ml ({dur_fluid_type.lower()})",
                    quantitative_basis="REFERENCE_RANGE",
                    scientific_citation="Sawka et al., 2007 (ACSM Fluid Replacement, DOI: 10.1249/mss.0b013e31802fa199)",
                )
            )

            if s.duration_min >= 75.0 or (
                s.duration_min >= 60.0 and s.planned_intensity_1_10 >= 8.5
            ):
                dur_carb_plan = 35.0 if s.duration_min < 95 else 45.0
                all_targets.append(
                    NutrientTargetItem(
                        target_id=f"{s.session_id}-during-carbs",
                        session_id=s.session_id,
                        phase="During",
                        nutrient="carbs",
                        label="Mid-workout quick carbs",
                        unit="g",
                        planned_amount=dur_carb_plan,
                        range_low=25.0,
                        range_high=50.0,
                        consumed_amount=0.0,
                        remaining_amount=dur_carb_plan,
                        status="pending",
                        timing_window_label="Mid-way through training",
                        window_start_utc=s_start.isoformat().replace("+00:00", "Z"),
                        window_end_utc=s_end.isoformat().replace("+00:00", "Z"),
                        suggested_options=quick_carb_foods,
                        action_summary="25–45g quick carbs for 75+ min session",
                        quantitative_basis="REFERENCE_RANGE",
                        scientific_citation="Kerksick et al., 2017 (ISSN Position Stand, 30-60 g/h extended training)",
                    )
                )

            # --- AFTER WORKOUT TARGETS ---
            post_end = s_end + timedelta(hours=2, minutes=30)
            prot_mult = 0.35 if (meal_cat == PreWorkoutMealCategory.FASTED_OR_EMPTY or high_demand) else 0.30
            post_prot_low = _round_5(0.25 * ref_bw) if has_bw else 20.0
            post_prot_high = _round_5(0.40 * ref_bw) if has_bw else 35.0
            post_prot_plan = _round_5(prot_mult * ref_bw) if has_bw else 28.0

            carb_mult = 1.2 if (multi_workout_day or high_demand) else 0.9
            post_carb_low = _round_5(0.8 * ref_bw) if has_bw else 50.0
            post_carb_high = _round_5(1.2 * ref_bw) if has_bw else 85.0
            post_carb_plan = _round_5(carb_mult * ref_bw) if has_bw else (75.0 if multi_workout_day else 60.0)

            post_fluid_plan = 650.0 if verified_warm else 500.0

            all_targets.extend(
                [
                    NutrientTargetItem(
                        target_id=f"{s.session_id}-post-protein",
                        session_id=s.session_id,
                        phase="After",
                        nutrient="protein",
                        label="Recovery protein",
                        unit="g",
                        planned_amount=post_prot_plan,
                        range_low=post_prot_low,
                        range_high=post_prot_high,
                        consumed_amount=0.0,
                        remaining_amount=post_prot_plan,
                        status="pending",
                        timing_window_label="Within 1–2 hours after training",
                        window_start_utc=s_end.isoformat().replace("+00:00", "Z"),
                        window_end_utc=post_end.isoformat().replace("+00:00", "Z"),
                        suggested_options=protein_foods,
                        action_summary=f"Eat ~{int(post_prot_plan)}g ({int(post_prot_low)}–{int(post_prot_high)}g) protein",
                        quantitative_basis=basis,
                        scientific_citation="Morton et al., 2018 (Br J Sports Med, DOI: 10.1136/bjsports-2017-097608)",
                    ),
                    NutrientTargetItem(
                        target_id=f"{s.session_id}-post-carbs",
                        session_id=s.session_id,
                        phase="After",
                        nutrient="carbs",
                        label="Recovery carbs",
                        unit="g",
                        planned_amount=post_carb_plan,
                        range_low=post_carb_low,
                        range_high=post_carb_high,
                        consumed_amount=0.0,
                        remaining_amount=post_carb_plan,
                        status="pending",
                        timing_window_label="With your post-workout meal",
                        window_start_utc=s_end.isoformat().replace("+00:00", "Z"),
                        window_end_utc=post_end.isoformat().replace("+00:00", "Z"),
                        suggested_options=carb_foods,
                        action_summary=f"Include ~{int(post_carb_plan)}g ({int(post_carb_low)}–{int(post_carb_high)}g) carbs",
                        quantitative_basis=basis,
                        scientific_citation="Kerksick et al., 2017; Thomas et al., 2016",
                    ),
                    NutrientTargetItem(
                        target_id=f"{s.session_id}-post-fluid",
                        session_id=s.session_id,
                        phase="After",
                        nutrient="fluid",
                        label="Recovery rehydration",
                        unit="ml",
                        planned_amount=post_fluid_plan,
                        range_low=500.0,
                        range_high=750.0,
                        consumed_amount=0.0,
                        remaining_amount=post_fluid_plan,
                        status="pending",
                        timing_window_label="Over 1–2 hours after workout",
                        window_start_utc=s_end.isoformat().replace("+00:00", "Z"),
                        window_end_utc=post_end.isoformat().replace("+00:00", "Z"),
                        recommended_fluid_type="Water (with normal salted meal)"
                        if verified_warm
                        else "Water",
                        suggested_options=["Water (500 ml)"],
                        action_summary=f"Rehydrate with ~{int(post_fluid_plan)} ml water",
                        quantitative_basis="REFERENCE_RANGE",
                        scientific_citation="Sawka et al., 2007 (ACSM Fluid Replacement)",
                    ),
                ]
            )

        # --- SINGLE-PASS CHRONOLOGICAL ALLOCATION (NO DOUBLE COUNTING!) ---
        all_targets.sort(key=lambda t: _parse_utc(t.window_end_utc))
        intake_events: List[Tuple[datetime, Dict[str, float]]] = []

        for f in req.recorded_foods:
            intake_events.append(
                (
                    _parse_utc(f.time_utc),
                    {
                        "carbs": f.grams * (f.carbs_per_100g or 0.0) / 100.0,
                        "protein": f.grams * (f.protein_per_100g or 0.0) / 100.0,
                    },
                )
            )
        for d in req.recorded_drinks:
            intake_events.append(
                (
                    _parse_utc(d.time_utc),
                    {"fluid": float(d.ml * d.count)},
                )
            )
        intake_events.sort(key=lambda pair: pair[0])

        plan_adjusted_by_intake = False
        for at, pool in intake_events:
            # Only already-consumed intake adjusts the plan; pre-planned future
            # entries are not treated as completed adherence (§7.7).
            if at > intake_cutoff:
                continue
            for t in all_targets:
                w_start = _parse_utc(t.window_start_utc)
                w_end = _parse_utc(t.window_end_utc)
                if at < w_start or at >= w_end:
                    continue
                avail = pool.get(t.nutrient, 0.0)
                if avail <= 0 or t.remaining_amount <= 0:
                    continue
                used = min(avail, t.remaining_amount)
                pool[t.nutrient] = avail - used
                t.consumed_amount = round(t.consumed_amount + used, 1)
                t.remaining_amount = round(max(0.0, t.planned_amount - t.consumed_amount), 1)
                plan_adjusted_by_intake = True

        for t in all_targets:
            if t.remaining_amount <= 0.5:
                t.remaining_amount = 0.0
                t.status = "completed"
                t.action_summary = f"Completed ({int(round(t.consumed_amount))} {t.unit} logged)"
            elif t.consumed_amount > 0:
                t.status = "partial"
                t.action_summary = (
                    f"{int(round(t.remaining_amount))} {t.unit} left "
                    f"({int(round(t.consumed_amount))}/{int(round(t.planned_amount))} {t.unit} logged)"
                )

        # Conservative handling of UNMEASURED intake (§7.2): a logged food whose
        # carbohydrate/protein composition is unknown, falling inside a target window,
        # means we cannot confirm whether that dose was met. Rather than confidently
        # telling the athlete to eat a full extra portion, soften that target's guidance.
        # Numeric targets are preserved untouched for research; only the user-facing
        # action text changes, with no technical jargon exposed.
        unmeasured_targets: set = set()
        for food in req.recorded_foods:
            f_time = _parse_utc(food.time_utc)
            if f_time > intake_cutoff:
                continue
            missing_nutrients = []
            if food.carbs_per_100g is None:
                missing_nutrients.append("carbs")
            if food.protein_per_100g is None:
                missing_nutrients.append("protein")
            if not missing_nutrients:
                continue
            for t in all_targets:
                if t.nutrient in missing_nutrients and (
                    _parse_utc(t.window_start_utc) <= f_time < _parse_utc(t.window_end_utc)
                ):
                    unmeasured_targets.add(t.target_id)

        for t in all_targets:
            if t.target_id in unmeasured_targets and t.status != "completed":
                t.action_summary = (
                    "You logged a food we couldn't measure — have a normal portion and "
                    "adjust to how you feel."
                )

        # Build active session's Before / During / After blocks
        active_targets = [
            t for t in all_targets if t.session_id == active_session.session_id
        ]

        def _phase_block(
            phase_key: str, headline: str, timing_lbl: str, tips: List[str]
        ) -> PhaseRecommendationBlock:
            p_targets = [t for t in active_targets if t.phase == phase_key]
            # Targets touched by unmeasured intake are excluded from the numeric
            # "remaining" summary; they get a conservative qualitative line instead.
            p_unmeasured = [t for t in p_targets if t.target_id in unmeasured_targets]
            pending = [
                t for t in p_targets
                if t.remaining_amount > 0 and t.target_id not in unmeasured_targets
            ]
            if not p_targets and phase_key == "Before" and heavy_pre_meal_logged:
                summary = "Pre-workout meal logged — let food settle and sip water lightly."
            elif pending:
                summary = " · ".join(
                    f"{int(round(t.remaining_amount))}{t.unit} {t.nutrient}"
                    for t in pending
                ) + " remaining"
            elif p_unmeasured:
                summary = (
                    "You've logged food we couldn't fully measure — eat a normal balanced "
                    "portion and adjust to how you feel."
                )
            elif p_targets:
                summary = f"All {phase_key.lower()}-workout targets met."
            else:
                summary = tips[0] if tips else headline
            return PhaseRecommendationBlock(
                phase=phase_key,  # type: ignore[arg-type]
                headline=headline,
                timing_label=timing_lbl,
                summary=summary,
                targets=p_targets,
                qualitative_tips=tips,
            )

        # Environment note respecting indoor vs outdoor provenance (Image 2 requirement)
        if req.environment_type == EnvironmentType.INDOOR_AC:
            temp_note = (
                f"Indoor AC gym ({req.temperature_c:.0f}°C) — cool air can hide thirst, so sip water between sets."
                if req.temperature_c is not None
                else "Indoor AC gym — cool air can hide thirst, so take regular sips between sets."
            )
        elif (
            req.environment_type == EnvironmentType.INDOOR_NON_AC
            and req.environmental_data_source == EnvironmentalDataSource.OPENWEATHER
        ):
            temp_note = (
                f"Non-AC gym (outdoors ~{req.temperature_c:.0f}°C) — indoor warmth & airflow vary, so drink to thirst."
                if req.temperature_c is not None
                else "Non-AC gym — keep water handy and drink between sets."
            )
        elif verified_warm:
            temp_note = (
                f"Warm conditions ({req.temperature_c:.0f}°C"
                + (f", {req.humidity_pct:.0f}% humidity" if high_humidity else "")
                + ") — keep extra water nearby."
            )
        else:
            temp_note = "Keep water nearby and sip comfortably between sets."

        phases = {
            "Before": _phase_block(
                "Before",
                "Carbohydrate & fluid prep",
                "1–3 hours before training",
                [
                    "Choose easy-to-digest carbs before lifting; save heavy high-fat meals for later.",
                    "Routine gym prep only — specialized multi-day competition carb-loading is not needed.",
                ],
            ),
            "During": _phase_block(
                "During",
                "Stay hydrated between sets",
                "Throughout your workout",
                [
                    temp_note,
                    "Plain water is ideal for most sessions under 75 min; add sports/electrolyte drinks only for long or sweaty workouts.",
                ],
            ),
            "After": _phase_block(
                "After",
                "Protein, carbs & rehydration",
                "Within 1–2 hours after finishing",
                (
                    [
                        "This is a longer or harder planned session — have your recovery meal "
                        "soon after finishing rather than waiting."
                    ]
                    if active_high_demand
                    else []
                )
                + [
                    "Pair high-quality protein with carbs in your next meal to support muscle repair.",
                    "Rehydrate steadily over the next couple of hours"
                    + (" and include normal salted food after sweating." if verified_warm else "."),
                ],
            ),
        }

        today_drinks_ml = sum(
            d.ml * d.count
            for d in req.recorded_drinks
            if _parse_utc(d.time_utc) <= intake_cutoff
            and _local_date(_parse_utc(d.time_utc)) == _local_date(now)
        )
        electrolyte_ok = bool(verified_warm and active_session.duration_min >= 60)
        during_fluid_t = next(
            (t for t in active_targets if t.phase == "During" and t.nutrient == "fluid"),
            None,
        )
        pre_fluid_t = next(
            (t for t in active_targets if t.phase == "Before" and t.nutrient == "fluid"),
            None,
        )
        post_fluid_t = next(
            (t for t in active_targets if t.phase == "After" and t.nutrient == "fluid"),
            None,
        )

        hydration_summary = HydrationRecommendationSummary(
            primary_fluid_type=(
                during_fluid_t.recommended_fluid_type
                if during_fluid_t and during_fluid_t.recommended_fluid_type
                else "Water"
            ),
            electrolyte_considered=electrolyte_ok,
            electrolyte_note=(
                "Warm 60+ min session: a light electrolyte or sports drink is suitable alongside water."
                if electrolyte_ok
                else "Plain water is recommended for this session; normal meals cover daily electrolytes."
            ),
            ors_guidance_note=(
                "Oral rehydration solutions (e.g., Jeewani) are clinical dehydration products and are not needed for routine workouts."
            ),
            pre_workout_ml_range=(
                f"{int(pre_fluid_t.range_low)}–{int(pre_fluid_t.range_high)} ml"
                if pre_fluid_t
                else "350–500 ml"
            ),
            during_workout_ml_range=(
                f"{int(during_fluid_t.range_low)}–{int(during_fluid_t.range_high)} ml"
                if during_fluid_t
                else "400–700 ml"
            ),
            post_workout_ml_range=(
                f"{int(post_fluid_t.range_low)}–{int(post_fluid_t.range_high)} ml"
                if post_fluid_t
                else "500–750 ml"
            ),
            environment_note=temp_note,
            confirmed_today_ml=today_drinks_ml,
        )

        full_day_summary: Optional[Dict[str, Any]] = None
        if req.full_day_nutrition:
            today_carbs = sum(
                f.grams * (f.carbs_per_100g or 0.0) / 100.0
                for f in req.recorded_foods
                if _parse_utc(f.time_utc) <= intake_cutoff
                and _local_date(_parse_utc(f.time_utc)) == _local_date(now)
            )
            today_prot = sum(
                f.grams * (f.protein_per_100g or 0.0) / 100.0
                for f in req.recorded_foods
                if _parse_utc(f.time_utc) <= intake_cutoff
                and _local_date(_parse_utc(f.time_utc)) == _local_date(now)
            )
            if has_bw:
                full_day_summary = {
                    "enabled": True,
                    "protein_range_g": f"{int(round(1.6 * bw))}–{int(round(2.2 * bw))} g/day",
                    "carbs_range_g": f"{int(round(3.0 * bw))}–{int(round(5.0 * bw))} g/day",
                    "logged_today_protein_g": round(today_prot, 1),
                    "logged_today_carbs_g": round(today_carbs, 1),
                    "basis": "BODY_WEIGHT_SCALED",
                }
            else:
                full_day_summary = {
                    "enabled": True,
                    "guidance": "Spread 3–4 protein-rich meals evenly across the day (add body weight in Profile/Home for daily gram ranges).",
                    "logged_today_protein_g": round(today_prot, 1),
                    "logged_today_carbs_g": round(today_carbs, 1),
                    "basis": "QUALITATIVE_NO_BODY_WEIGHT",
                }

        update_reasons: List[str] = []
        if plan_adjusted_by_intake:
            update_reasons.append("intake_recorded")
        if multi_workout_day:
            update_reasons.append("multiple_workouts_same_day")
        if heavy_pre_meal_logged:
            update_reasons.append("recent_heavy_meal_caution")

        return RecommendationPlanResponse(
            active_session_id=None if synthesized_default else active_session.session_id,
            active_session_name=active_session.name,
            recommended_active_phase=recommended_phase,  # type: ignore[arg-type]
            plan_updated=len(update_reasons) > 0,
            plan_update_reasons=update_reasons,
            missing_inputs=missing_inputs,
            phases=phases,
            all_targets=all_targets,
            consumption_feedback=feedback,
            hydration_summary=hydration_summary,
            full_day_summary=full_day_summary,
            scientific_metadata={
                "synthesized_default_session": synthesized_default,
                "verified_warm_environment": verified_warm,
                "multi_workout_day": multi_workout_day,
                "inferred_meal_category": meal_cat.value if meal_cat else None,
                "unvalidated_predictions_used_for_dosing": False,
                # Predicted Session Load (AU = predicted RPE x planned minutes) is recorded
                # research context; recovery priority follows the planned high-demand rule.
                "predicted_session_load": predicted_session_load,
                "predicted_session_load_unit": "AU_RPE_x_min",
                "predicted_session_rpe_used": pred_rpe is not None,
                "recovery_priority": "elevated" if active_high_demand else "standard",
                # Foods logged without carbohydrate/protein composition are flagged, never
                # silently counted as zero (§7.2): reconciliation and daily totals that
                # involve these entries may understate true intake.
                "incomplete_nutrition_entries": [
                    f.id
                    for f in req.recorded_foods
                    if f.carbs_per_100g is None or f.protein_per_100g is None
                ],
                "nutrition_totals_may_understate": any(
                    f.carbs_per_100g is None or f.protein_per_100g is None
                    for f in req.recorded_foods
                ),
                "citations": [
                    "Kerksick et al., 2017 (DOI: 10.1186/s12970-017-0189-4)",
                    "Thomas et al., 2016 (DOI: 10.1249/MSS.0000000000000852)",
                    "Morton et al., 2018 (DOI: 10.1136/bjsports-2017-097608)",
                    "Sawka et al., 2007 (DOI: 10.1249/mss.0b013e31802fa199)",
                ],
            },
        )
