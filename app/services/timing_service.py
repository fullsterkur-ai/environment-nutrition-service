"""
app/services/timing_service.py

Context-aware nutrition and hydration timing engine service.
Component: Environmental Quality & Nutrition Timing Optimizer (TEQS)

Generates qualitative, explainable educational timing guidance for pre-workout,
during-workout, and post-workout phases based on contextual workout, environmental,
and readiness variables.
"""

from typing import List, Dict, Any
from app.schemas.timing import (
    TimingEvaluationRequest,
    TimingEvaluationResponse,
    TimingPhaseGuidance,
    EnvironmentType,
    EnvironmentalDataSource,
    PreWorkoutMealCategory,
)
from app.core.timing_rules import TIMING_RULES

# Provisional engineering heuristics — NOT validated clinical or physiological cutoffs.
PROVISIONAL_HEAT_TEMP_C = 28.0
PROVISIONAL_HIGH_HUMIDITY_PCT = 70.0
STALE_ENV_DATA_MINUTES = 60.0


class TimingService:
    """Service to evaluate context-aware nutrition and hydration timing guidance."""

    @staticmethod
    def _is_indoor_environment(env_type: EnvironmentType) -> bool:
        return env_type in (EnvironmentType.INDOOR_AC, EnvironmentType.INDOOR_NON_AC)

    @staticmethod
    def _is_outdoor_estimate_for_indoor(req: TimingEvaluationRequest) -> bool:
        return (
            TimingService._is_indoor_environment(req.environment_type)
            and req.environmental_data_source == EnvironmentalDataSource.OPENWEATHER
        )

    @staticmethod
    def _is_stale_environmental_data(req: TimingEvaluationRequest) -> bool:
        return (
            req.environmental_data_age_minutes is not None
            and req.environmental_data_age_minutes > STALE_ENV_DATA_MINUTES
        )

    @staticmethod
    def _evaluate_triggered_rules(req: TimingEvaluationRequest) -> List[str]:
        """Evaluates situational triggers and returns list of applicable rule IDs."""
        applied_rules: List[str] = []
        outdoor_est_for_indoor = TimingService._is_outdoor_estimate_for_indoor(req)
        stale_env = TimingService._is_stale_environmental_data(req)

        # 1. Environmental Rules
        # Conservative heat rule policy (Step 2A):
        # - High humidity alone (e.g., 15°C / 80% RH or 18°C / 85% RH) must NEVER trigger heat guidance.
        # - Missing temperature (temperature_c is None) or stale data must NEVER invent a heat trigger.
        # - Outdoor OpenWeather estimates must NOT be silently treated as measured indoor gym temperatures.
        if req.environment_type == EnvironmentType.INDOOR_AC:
            applied_rules.append("RULE_ENV_INDOOR_AC")
        elif (
            req.environment_type
            in [
                EnvironmentType.INDOOR_NON_AC,
                EnvironmentType.SEMI_OUTDOOR,
                EnvironmentType.OUTDOOR,
            ]
            and not outdoor_est_for_indoor
            and not stale_env
            and req.temperature_c is not None
            and req.temperature_c >= PROVISIONAL_HEAT_TEMP_C
        ):
            applied_rules.append("RULE_ENV_HEAT_HUMIDITY")

        if (
            req.environmental_data_source == EnvironmentalDataSource.OPENWEATHER
            or req.environment_type in [EnvironmentType.OUTDOOR, EnvironmentType.SEMI_OUTDOOR]
        ):
            applied_rules.append("RULE_ENV_OUTDOOR_DISCLAIMER")

        # 2. Duration & Intensity Rules
        # The short-session advice ("plain water is adequate without intra-workout carbohydrate")
        # is written for moderate intensity, so it must not fire for a short but very hard session.
        if req.planned_duration_min >= 75.0:
            applied_rules.append("RULE_DURATION_EXTENDED")
        elif req.planned_duration_min <= 45.0 and req.planned_intensity_1_10 < 8.0:
            applied_rules.append("RULE_DURATION_SHORT")

        if req.planned_intensity_1_10 >= 8.0:
            applied_rules.append("RULE_INTENSITY_HIGH")

        # 3. Meal Proximity Rules
        if req.pre_workout_meal_timing_category in [
            PreWorkoutMealCategory.FASTED_OR_EMPTY,
            PreWorkoutMealCategory.MORE_THAN_4_HOURS,
        ]:
            applied_rules.append("RULE_MEAL_FASTED_OR_REMOTE")
        elif req.pre_workout_meal_timing_category == PreWorkoutMealCategory.LESS_THAN_1_HOUR:
            applied_rules.append("RULE_MEAL_RECENT")

        # 4. Recovery & Readiness Rules
        if (req.sleep_hours is not None and req.sleep_hours < 6.0) or (
            req.readiness_1_5 is not None and req.readiness_1_5 <= 2.0
        ):
            applied_rules.append("RULE_RECOVERY_REDUCED")

        # 5. Exploratory TEQS Score Rules
        # Prevent an outdoor-derived TEQS value from automatically influencing indoor
        # nutrition guidance as if it were measured indoors.
        if (
            req.experimental_teqs_score is not None
            and req.experimental_teqs_score < 60.0
            and not outdoor_est_for_indoor
        ):
            applied_rules.append("RULE_TEQS_CONSTRAINED")

        return applied_rules

    def evaluate_timing(self, request: TimingEvaluationRequest) -> TimingEvaluationResponse:
        applied_rule_ids = self._evaluate_triggered_rules(request)
        outdoor_est_for_indoor = self._is_outdoor_estimate_for_indoor(request)
        stale_env = self._is_stale_environmental_data(request)

        # Determine thermal assessment & provenance status
        if outdoor_est_for_indoor:
            thermal_status = "UNCERTAIN_OUTDOOR_ESTIMATE_FOR_INDOOR"
        elif stale_env:
            thermal_status = "UNCERTAIN_STALE_ENVIRONMENTAL_DATA"
        elif request.temperature_c is None and request.humidity_pct is None:
            thermal_status = "UNCERTAIN_MISSING_TEMPERATURE_AND_HUMIDITY"
        elif request.temperature_c is None:
            thermal_status = "UNCERTAIN_MISSING_TEMPERATURE"
        elif request.environment_type == EnvironmentType.INDOOR_AC:
            if request.temperature_c >= PROVISIONAL_HEAT_TEMP_C:
                thermal_status = "INDOOR_AC_REPORTED_WARM_TEMPERATURE"
            else:
                thermal_status = "INDOOR_AC_FACILITY_CONTEXT_ONLY"
        elif "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids:
            if (
                request.humidity_pct is not None
                and request.humidity_pct >= PROVISIONAL_HIGH_HUMIDITY_PCT
            ):
                thermal_status = "PROVISIONAL_WARM_AND_HUMID_HEURISTIC"
            elif request.humidity_pct is None:
                thermal_status = "PROVISIONAL_WARM_HEURISTIC_HUMIDITY_MISSING"
            else:
                thermal_status = "PROVISIONAL_HOT_RELATIVELY_DRY_HEURISTIC"
        else:
            thermal_status = "BELOW_PROVISIONAL_HEAT_THRESHOLD"

        if request.experimental_teqs_score is None:
            teqs_status = "NOT_PROVIDED"
        elif outdoor_est_for_indoor:
            teqs_status = "SUPPRESSED_OUTDOOR_ESTIMATE_FOR_INDOOR"
        else:
            teqs_status = "EXPERIMENTAL_UNVALIDATED"

        # Separated Context Domains (Task 2)
        separated_context_domains = {
            "carbohydrate_timing_context": (
                "extended_session_glycogen_support"
                if "RULE_DURATION_EXTENDED" in applied_rule_ids
                else (
                    "high_intensity_glycolytic_support"
                    if "RULE_INTENSITY_HIGH" in applied_rule_ids
                    else (
                        "brief_moderate_endogenous_stores_adequate"
                        if "RULE_DURATION_SHORT" in applied_rule_ids
                        else "standard_session_carbohydrate_context"
                    )
                )
            ),
            "hydration_context": (
                "elevated_sweat_replacement_to_thirst"
                if "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids
                else (
                    "ac_blunted_thirst_awareness"
                    if "RULE_ENV_INDOOR_AC" in applied_rule_ids
                    else "baseline_thirst_guided_hydration"
                )
            ),
            "environmental_exposure_context": thermal_status,
        }

        # Build Normalized Input Context
        validated_context: Dict[str, Any] = {
            "workout_type": request.workout_type,
            "planned_duration_min": request.planned_duration_min,
            "planned_intensity_1_10": request.planned_intensity_1_10,
            "environment_type": request.environment_type.value,
            "environmental_data_source": request.environmental_data_source.value,
            "environmental_data_age_minutes": request.environmental_data_age_minutes,
            "temperature_c": request.temperature_c,
            "humidity_pct": request.humidity_pct,
            "thermal_assessment_status": thermal_status,
            "separated_context_domains": separated_context_domains,
            "sleep_hours": request.sleep_hours,
            "readiness_1_5": request.readiness_1_5,
            "pre_workout_meal_timing_category": (
                request.pre_workout_meal_timing_category.value
                if request.pre_workout_meal_timing_category
                else None
            ),
            "experimental_teqs_score": request.experimental_teqs_score,
            "teqs_validation_status": teqs_status,
        }

        # 1. PRE-WORKOUT GUIDANCE
        pre_guidance_items: List[str] = [
            "Maintain baseline fluid readiness before training by drinking water comfortably in the hours leading to your workout to avoid starting in a fluid deficit."
        ]
        pre_factors: List[str] = ["baseline_hydration"]

        if "RULE_MEAL_FASTED_OR_REMOTE" in applied_rule_ids:
            pre_guidance_items.append(
                "Because your last meal was remote or you are training fasted, an optional easily digestible carbohydrate-rich snack 30–60 minutes prior can help support training comfort and circulating energy if well tolerated."
            )
            pre_factors.append("fasted_or_remote_meal")

        if "RULE_MEAL_RECENT" in applied_rule_ids:
            pre_guidance_items.append(
                "Because a meal was consumed recently (<1 hour), prioritize gastric comfort. Avoid consuming heavy foods or large fluid boluses immediately before lifting to prevent digestive fullness or reflux during intra-abdominal bracing."
            )
            pre_factors.append("recent_meal_proximity")

        if "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids:
            env_phrase = (
                "outdoor"
                if request.environment_type == EnvironmentType.OUTDOOR
                else (
                    "semi-outdoor"
                    if request.environment_type == EnvironmentType.SEMI_OUTDOOR
                    else "non-air-conditioned indoor"
                )
            )
            if (
                request.humidity_pct is not None
                and request.humidity_pct >= PROVISIONAL_HIGH_HUMIDITY_PCT
            ):
                pre_guidance_items.append(
                    f"In warm and humid {env_phrase} conditions, prioritize pre-session fluid availability to support early sweat onset and thermal regulation."
                )
                pre_factors.append("heat_humidity_strain")
            else:
                pre_guidance_items.append(
                    f"In warm {env_phrase} conditions, prioritize pre-session fluid availability to support early sweat onset and evaporative heat regulation."
                )
                pre_factors.append("heat_humidity_strain")

        if "RULE_INTENSITY_HIGH" in applied_rule_ids:
            pre_guidance_items.append(
                "For high-intensity exertion (intensity ≥ 8/10), ensure pre-session energy availability to support elevated anaerobic glycolytic demand."
            )
            pre_factors.append("high_intensity")

        if "RULE_RECOVERY_REDUCED" in applied_rule_ids:
            pre_guidance_items.append(
                "With reduced sleep or readiness, perceived exertion may be elevated. Focus on foundational hydration and easily tolerated nutrition rather than relying heavily on stimulants."
            )
            pre_factors.append("low_readiness")

        pre_explanation = (
            "Pre-workout guidance focuses on establishing adequate fluid readiness and gastrointestinal comfort "
            "conditioned on meal proximity, thermal environment, and planned workout intensity."
        )

        pre_workout = TimingPhaseGuidance(
            phase="PRE_WORKOUT",
            title="Pre-Workout Preparation & Fluid Readiness",
            guidance=pre_guidance_items,
            contextual_factors=pre_factors,
            explanation=pre_explanation,
            evidence_status="EDUCATIONAL_PROTOTYPE_UNVALIDATED",
        )

        # 2. DURING-WORKOUT GUIDANCE
        during_guidance_items: List[str] = [
            "Keep water or fluids readily accessible and drink according to thirst and comfort to maintain training stamina."
        ]
        during_factors: List[str] = ["baseline_fluid_access"]

        if "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids:
            if (
                request.humidity_pct is not None
                and request.humidity_pct >= PROVISIONAL_HIGH_HUMIDITY_PCT
            ):
                during_guidance_items.append(
                    "In warm and humid settings, sweat rates increase while high humidity impairs evaporative cooling. Drink to thirst regularly between exercise sets and seek airflow or shade between working intervals to support cooling comfort."
                )
            else:
                during_guidance_items.append(
                    "In warm ambient settings, sweat rates increase to support evaporative heat loss. Drink to thirst regularly between exercise sets and seek airflow or shade between working intervals to support cooling comfort."
                )
            during_factors.append("elevated_sweat_rate")

        if "RULE_ENV_INDOOR_AC" in applied_rule_ids:
            if outdoor_est_for_indoor:
                during_guidance_items.append(
                    "In an indoor air-conditioned facility, outdoor OpenWeather readings do not measure indoor gym air, and air conditioning alone cannot be assumed to guarantee a cool environment. Keep fluids accessible and sip according to indoor thirst and comfort."
                )
            elif (
                request.temperature_c is not None
                and request.temperature_c >= PROVISIONAL_HEAT_TEMP_C
            ):
                during_guidance_items.append(
                    "Although this session is in an indoor air-conditioned setting, reported temperature is elevated—do not assume air conditioning guarantees thermal safety when cooling is inadequate. Keep fluids accessible, drink to thirst between sets, and monitor thermal comfort."
                )
            else:
                during_guidance_items.append(
                    "In climate-controlled air conditioning, cooler ambient sensations may blunt thirst cues while respiratory and metabolic fluid losses still occur (note that air conditioning is recorded as context and does not guarantee thermal safety without indoor measurement). Keep fluids accessible and sip periodically."
                )
            during_factors.append("air_conditioned_environment")

        if (
            outdoor_est_for_indoor
            and request.environment_type == EnvironmentType.INDOOR_NON_AC
        ):
            during_guidance_items.append(
                "Outdoor OpenWeather temperature and humidity estimates do not measure conditions inside an indoor non-air-conditioned gym; monitor actual indoor warmth, ventilation, and thirst closely."
            )
            during_factors.append("outdoor_estimate_indoor_uncertainty")

        if "RULE_DURATION_SHORT" in applied_rule_ids:
            if "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids:
                during_guidance_items.append(
                    "Carbohydrate context: For brief sessions (≤ 45 minutes) at moderate intensity, resting energy stores are typically adequate without requiring intra-workout carbohydrate fueling; for hydration in warm conditions, drink plain water or fluids to thirst between sets."
                )
            else:
                during_guidance_items.append(
                    "Carbohydrate context: For brief sessions (≤ 45 minutes) at moderate intensity, plain water for comfort is typically adequate without requiring intra-workout carbohydrate fueling."
                )
            during_factors.append("short_duration")

        if "RULE_DURATION_EXTENDED" in applied_rule_ids:
            during_guidance_items.append(
                "For extended training of 75 minutes or longer (≥ 75 minutes), muscular glycogen depletion and cumulative fluid loss become more pronounced. Consider access to easily digestible carbohydrate fluids or foods to sustain training output."
            )
            during_factors.append("extended_duration")

        if "RULE_TEQS_CONSTRAINED" in applied_rule_ids:
            during_guidance_items.append(
                "Because cumulative prototype environmental and readiness indicators are sub-optimal, rate of perceived exertion (RPE) may elevate faster than usual. Take slightly longer rest intervals between heavy working sets if necessary."
            )
            during_factors.append("teqs_limiters_active")

        during_explanation = (
            "During-workout guidance separates carbohydrate fueling context, hydration comfort, and environmental "
            "exposure context without imposing rigid fluid volume or supplement mandates."
        )

        during_workout = TimingPhaseGuidance(
            phase="DURING_WORKOUT",
            title="Intra-Workout Hydration & Session Comfort",
            guidance=during_guidance_items,
            contextual_factors=during_factors,
            explanation=during_explanation,
            evidence_status="EDUCATIONAL_PROTOTYPE_UNVALIDATED",
        )

        # 3. POST-WORKOUT GUIDANCE
        post_guidance_items: List[str] = [
            "Plan a balanced recovery meal or snack containing protein and carbohydrates according to your regular daily meal schedule to support muscle protein synthesis and recovery.",
            "Rehydrate gradually after exercise by drinking fluids to quench thirst and restoring fluid balance across subsequent hours.",
        ]
        post_factors: List[str] = ["protein_synthesis", "fluid_restoration"]

        if "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids:
            post_guidance_items.append(
                "Following workouts in warm conditions with noticeable sweat loss, include normal dietary sodium/electrolytes through regular foods or beverages to facilitate effective fluid retention."
            )
            post_factors.append("electrolyte_restoration")

        if "RULE_DURATION_EXTENDED" in applied_rule_ids or "RULE_INTENSITY_HIGH" in applied_rule_ids:
            post_guidance_items.append(
                "Given the high intensity or extended duration, prioritize carbohydrate-containing whole foods in your post-training meal to replenish glycogen stores."
            )
            post_factors.append("glycogen_replenishment")

        if "RULE_RECOVERY_REDUCED" in applied_rule_ids:
            post_guidance_items.append(
                "With reduced baseline sleep or readiness, prioritize restorative nutrition and adequate sleep in the following evening to facilitate neuromuscular recovery."
            )
            post_factors.append("neuromuscular_recovery")

        post_explanation = (
            "Post-workout recovery emphasizes gradual rehydration to thirst and balanced dietary intake "
            "supporting muscle remodeling and energy store replenishment."
        )

        post_workout = TimingPhaseGuidance(
            phase="POST_WORKOUT",
            title="Post-Workout Recovery & Rehydration",
            guidance=post_guidance_items,
            contextual_factors=post_factors,
            explanation=post_explanation,
            evidence_status="EDUCATIONAL_PROTOTYPE_UNVALIDATED",
        )

        # 4. OVERALL EXPLANATION & NARRATIVE
        temp_str = (
            f"{request.temperature_c:.1f}°C"
            if request.temperature_c is not None
            else "temperature not provided"
        )
        hum_str = (
            f"{request.humidity_pct:.1f}% humidity"
            if request.humidity_pct is not None
            else "humidity not provided"
        )

        overall_narrative_parts: List[str] = [
            f"Guidance tailored for a {request.planned_duration_min:.0f}-minute {request.workout_type} session "
            f"at planned intensity {request.planned_intensity_1_10:.1f}/10 in a {request.environment_type.value} setting."
        ]

        if "RULE_ENV_HEAT_HUMIDITY" in applied_rule_ids:
            overall_narrative_parts.append(
                f"Elevated thermal conditions ({temp_str}, {hum_str}; provisional ≥28.0°C engineering heuristic, not a validated clinical threshold) "
                "increase sweat loss, making fluid availability and cooling comfort primary priorities."
            )
        elif "RULE_ENV_INDOOR_AC" in applied_rule_ids:
            if outdoor_est_for_indoor:
                overall_narrative_parts.append(
                    f"Facility is classified as indoor air-conditioned, while reported weather ({temp_str}, {hum_str}) comes from an outdoor OpenWeather estimate. "
                    "Outdoor estimates may not reflect indoor conditions, and air conditioning alone is not assumed to guarantee a cool or safe gym."
                )
            elif (
                request.temperature_c is not None
                and request.temperature_c >= PROVISIONAL_HEAT_TEMP_C
            ):
                overall_narrative_parts.append(
                    f"Facility is classified as indoor air-conditioned, but reported ambient conditions ({temp_str}, {hum_str}) are warm; "
                    "air conditioning is not assumed to guarantee thermal relief when indoor temperature is elevated."
                )
            else:
                overall_narrative_parts.append(
                    f"Indoor air conditioning is recorded as facility context ({temp_str}, {hum_str}); baseline hydration availability remains recommended without assuming AC guarantees thermal safety."
                )
        elif outdoor_est_for_indoor:
            overall_narrative_parts.append(
                f"Reported weather ({temp_str}, {hum_str}) comes from an outdoor OpenWeather estimate for an indoor non-AC facility; "
                "outdoor temperature is not treated as measured indoor temperature, so indoor thermal strain is uncertain."
            )
        elif stale_env:
            overall_narrative_parts.append(
                f"Environmental observations ({temp_str}, {hum_str}) are stale ({request.environmental_data_age_minutes:.0f} minutes old); "
                "thermal conditions are treated as uncertain rather than triggering heat rules."
            )
        elif request.temperature_c is None:
            overall_narrative_parts.append(
                f"Environmental uncertainty: ambient temperature was not provided ({temp_str}, {hum_str}), "
                "so heat-strain conditions cannot be assessed from humidity alone."
            )
        else:
            overall_narrative_parts.append(
                f"Ambient conditions ({temp_str}, {hum_str}) are below the provisional 28.0°C heat-strain heuristic threshold; "
                "high humidity alone in cool or moderate temperatures does not trigger heat-strain guidance."
            )

        if "RULE_ENV_OUTDOOR_DISCLAIMER" in applied_rule_ids:
            if request.environmental_data_source == EnvironmentalDataSource.OPENWEATHER:
                overall_narrative_parts.append(
                    "Note: Outdoor weather values represent ambient estimates from OpenWeather and must not be interpreted as direct indoor gym measurements."
                )
            else:
                overall_narrative_parts.append(
                    "Note: Outdoor or semi-outdoor training conditions are influenced by local sun exposure, radiant heat, and airflow."
                )

        if outdoor_est_for_indoor and request.experimental_teqs_score is not None:
            overall_narrative_parts.append(
                f"Outdoor-derived prototype TEQS score ({request.experimental_teqs_score:.1f}/100) was not used to trigger indoor timing rules because outdoor OpenWeather estimates do not measure indoor gym conditions."
            )
        elif "RULE_TEQS_CONSTRAINED" in applied_rule_ids:
            overall_narrative_parts.append(
                f"An exploratory TEQS score of {request.experimental_teqs_score:.1f}/100 reflects active situational limiters. "
                "(Note: TEQS is strictly an EXPERIMENTAL_UNVALIDATED research baseline, not a clinical threshold)."
            )

        overall_explanation = " ".join(overall_narrative_parts)

        return TimingEvaluationResponse(
            validated_input_context=validated_context,
            pre_workout_guidance=pre_workout,
            during_workout_guidance=during_workout,
            post_workout_guidance=post_workout,
            applied_rules=applied_rule_ids,
            explanation=overall_explanation,
            evidence_status="EXPERIMENTAL_RULE_BASED",
            research_disclaimer=(
                "This timing engine is an educational research prototype providing general sports nutrition guidance. "
                "It does NOT offer medical nutrition therapy, clinical diagnoses, or individualized dietary prescriptions. "
                "Exploratory TEQS scores are unvalidated development placeholders and must not be treated as clinical safety thresholds."
            ),
        )


timing_service = TimingService()
