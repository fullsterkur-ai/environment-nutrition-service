"""
tests/test_timing_api.py

Automated Test Suite for Context-Aware Nutrition and Hydration Timing Engine.
Component: Environmental Quality & Nutrition Timing Optimizer (TEQS)

Covers:
1. Valid timing requests with full pre/during/post guidance generation.
2. Graceful handling of missing optional inputs with appropriate defaults and uncertainty reporting.
3. Input validation rejections (HTTP 422 for out-of-range duration, intensity, score, sleep, invalid enums).
4. Step 2A heat/humidity scenarios (15°C/80% RH, 18°C/85% RH, warm+humid, hot+dry, missing temperature, indoor AC with outdoor estimates).
5. Non-contradictory guidance for short moderate workouts in hot conditions & separated context domains.
6. Indoor/outdoor provenance validation (OPENWEATHER, SENSOR, MANUAL, NOT_SPECIFIED) and stale data uncertainty.
7. Naming/formatting bug fixes (0.0°C formatting, RULE_RECOVERY_REDUCED rename + legacy alias, >=75 min wording, outdoor/indoor phrasing).
8. Strict absence of unsupported precise quantities (no ml, g, kcal, or supplement doses).
"""

import re
import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.core.timing_rules import TIMING_RULES
from app.schemas.timing import (
    EnvironmentType,
    EnvironmentalDataSource,
    PreWorkoutMealCategory,
)


class TestTimingAPI(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_valid_timing_request_baseline(self):
        """Verify POST /api/v1/timing/evaluate returns structured 3-phase educational guidance."""
        payload = {
            "workout_type": "Mixed Strength",
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_NON_AC",
        }
        resp = self.client.post("/api/v1/timing/evaluate", json=payload)
        self.assertEqual(resp.status_code, 200)

        data = resp.json()
        self.assertIn("validated_input_context", data)
        self.assertIn("pre_workout_guidance", data)
        self.assertIn("during_workout_guidance", data)
        self.assertIn("post_workout_guidance", data)
        self.assertIn("applied_rules", data)
        self.assertIn("explanation", data)
        self.assertEqual(data["evidence_status"], "EXPERIMENTAL_RULE_BASED")
        self.assertIn("educational research prototype", data["research_disclaimer"])

        # Check separated context domains exist in validated_input_context
        domains = data["validated_input_context"]["separated_context_domains"]
        self.assertIn("carbohydrate_timing_context", domains)
        self.assertIn("hydration_context", domains)
        self.assertIn("environmental_exposure_context", domains)

        # Check phase objects
        for phase_key, expected_phase in [
            ("pre_workout_guidance", "PRE_WORKOUT"),
            ("during_workout_guidance", "DURING_WORKOUT"),
            ("post_workout_guidance", "POST_WORKOUT"),
        ]:
            phase = data[phase_key]
            self.assertEqual(phase["phase"], expected_phase)
            self.assertIsInstance(phase["guidance"], list)
            self.assertGreater(len(phase["guidance"]), 0)
            self.assertIsInstance(phase["contextual_factors"], list)
            self.assertIsInstance(phase["explanation"], str)
            self.assertEqual(phase["evidence_status"], "EDUCATIONAL_PROTOTYPE_UNVALIDATED")

    def test_missing_optional_inputs_graceful(self):
        """Verify minimal payload with only required duration and intensity succeeds cleanly and reports uncertainty."""
        payload = {
            "planned_duration_min": 45.0,
            "planned_intensity_1_10": 6.0,
        }
        resp = self.client.post("/api/v1/timing/evaluate", json=payload)
        self.assertEqual(resp.status_code, 200)

        data = resp.json()
        ctx = data["validated_input_context"]
        self.assertIsNone(ctx["temperature_c"])
        self.assertIsNone(ctx["humidity_pct"])
        self.assertIsNone(ctx["sleep_hours"])
        self.assertIsNone(ctx["readiness_1_5"])
        self.assertIsNone(ctx["experimental_teqs_score"])
        self.assertEqual(ctx["teqs_validation_status"], "NOT_PROVIDED")
        self.assertEqual(ctx["environment_type"], "INDOOR_NON_AC")
        self.assertEqual(ctx["environmental_data_source"], "NOT_SPECIFIED")
        self.assertEqual(
            ctx["thermal_assessment_status"],
            "UNCERTAIN_MISSING_TEMPERATURE_AND_HUMIDITY",
        )
        self.assertIn("Environmental uncertainty", data["explanation"])

    def test_invalid_input_validation(self):
        """Verify boundary violations trigger HTTP 422 Unprocessable Entity."""
        base = {
            "workout_type": "Deadlift",
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
        }

        # Duration <= 0
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, planned_duration_min=0.0)).status_code, 422
        )

        # Duration > 360
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, planned_duration_min=400.0)).status_code, 422
        )

        # Intensity < 1
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, planned_intensity_1_10=0.0)).status_code, 422
        )

        # Intensity > 10
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, planned_intensity_1_10=11.0)).status_code, 422
        )

        # TEQS score > 100
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, experimental_teqs_score=110.0)).status_code, 422
        )

        # TEQS score < 0
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, experimental_teqs_score=-5.0)).status_code, 422
        )

        # Sleep hours > 24
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, sleep_hours=25.0)).status_code, 422
        )

        # Readiness > 5
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, readiness_1_5=6.0)).status_code, 422
        )

        # Invalid EnvironmentType enum
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, environment_type="UNDERWATER")).status_code, 422
        )

        # Invalid MealCategory enum
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, pre_workout_meal_timing_category="YESTERDAY")).status_code, 422
        )

        # Invalid EnvironmentalDataSource enum
        self.assertEqual(
            self.client.post("/api/v1/timing/evaluate", json=dict(base, environmental_data_source="RANDOM_SOURCE")).status_code, 422
        )

    def test_indoor_ac_context_handling(self):
        """Verify INDOOR_AC triggers RULE_ENV_INDOOR_AC without assuming AC guarantees safety."""
        payload = {
            "workout_type": "Bench Press",
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_AC",
        }
        resp = self.client.post("/api/v1/timing/evaluate", json=payload)
        self.assertEqual(resp.status_code, 200)

        data = resp.json()
        self.assertIn("RULE_ENV_INDOOR_AC", data["applied_rules"])
        during_text = " ".join(data["during_workout_guidance"]["guidance"])
        self.assertIn("air conditioning", during_text.lower())
        self.assertIn("does not guarantee thermal safety", during_text.lower())

    def test_outdoor_heat_humidity_context_handling(self):
        """Verify hot outdoor setting triggers RULE_ENV_HEAT_HUMIDITY and RULE_ENV_OUTDOOR_DISCLAIMER."""
        payload = {
            "workout_type": "Cardio / Conditioning",
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "OUTDOOR",
            "environmental_data_source": "OPENWEATHER",
            "temperature_c": 32.0,
            "humidity_pct": 78.0,
        }
        resp = self.client.post("/api/v1/timing/evaluate", json=payload)
        self.assertEqual(resp.status_code, 200)

        data = resp.json()
        self.assertIn("RULE_ENV_HEAT_HUMIDITY", data["applied_rules"])
        self.assertIn("RULE_ENV_OUTDOOR_DISCLAIMER", data["applied_rules"])

        pre_text = " ".join(data["pre_workout_guidance"]["guidance"])
        self.assertIn("warm and humid outdoor conditions", pre_text.lower())
        self.assertNotIn("non-air-conditioned", pre_text.lower())

        during_text = " ".join(data["during_workout_guidance"]["guidance"])
        self.assertIn("sweat", during_text.lower())
        self.assertIn("Outdoor weather values represent ambient estimates", data["explanation"])

    def test_step2a_task1_heat_humidity_scenarios(self):
        """Verify all 6 Step 2A Task 1 heat/humidity scenarios behave conservatively."""
        # 1. 15°C / 80% RH -> cool + humid must NOT trigger heat rule
        r_15_80 = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "OUTDOOR",
            "environmental_data_source": "MANUAL",
            "temperature_c": 15.0,
            "humidity_pct": 80.0,
        }).json()
        self.assertNotIn("RULE_ENV_HEAT_HUMIDITY", r_15_80["applied_rules"])
        self.assertEqual(
            r_15_80["validated_input_context"]["thermal_assessment_status"],
            "BELOW_PROVISIONAL_HEAT_THRESHOLD",
        )

        # 2. 18°C / 85% RH -> cool + very humid must NOT trigger heat rule
        r_18_85 = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_NON_AC",
            "environmental_data_source": "SENSOR",
            "temperature_c": 18.0,
            "humidity_pct": 85.0,
        }).json()
        self.assertNotIn("RULE_ENV_HEAT_HUMIDITY", r_18_85["applied_rules"])

        # 3. Warm and humid conditions (29°C / 78% RH) -> triggers heat rule
        r_warm_humid = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_NON_AC",
            "environmental_data_source": "SENSOR",
            "temperature_c": 29.0,
            "humidity_pct": 78.0,
        }).json()
        self.assertIn("RULE_ENV_HEAT_HUMIDITY", r_warm_humid["applied_rules"])
        self.assertEqual(
            r_warm_humid["validated_input_context"]["thermal_assessment_status"],
            "PROVISIONAL_WARM_AND_HUMID_HEURISTIC",
        )

        # 4. Hot and relatively dry conditions (33°C / 40% RH) -> triggers heat rule without claiming high humidity
        r_hot_dry = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "OUTDOOR",
            "environmental_data_source": "MANUAL",
            "temperature_c": 33.0,
            "humidity_pct": 40.0,
        }).json()
        self.assertIn("RULE_ENV_HEAT_HUMIDITY", r_hot_dry["applied_rules"])
        self.assertEqual(
            r_hot_dry["validated_input_context"]["thermal_assessment_status"],
            "PROVISIONAL_HOT_RELATIVELY_DRY_HEURISTIC",
        )
        self.assertNotIn(
            "high humidity impairs",
            " ".join(r_hot_dry["during_workout_guidance"]["guidance"]).lower(),
        )

        # 5. Missing temperature (temperature_c=None, humidity_pct=85.0) -> reports uncertainty, does NOT invent heat trigger
        r_missing_temp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_NON_AC",
            "environmental_data_source": "MANUAL",
            "humidity_pct": 85.0,
        }).json()
        self.assertNotIn("RULE_ENV_HEAT_HUMIDITY", r_missing_temp["applied_rules"])
        self.assertEqual(
            r_missing_temp["validated_input_context"]["thermal_assessment_status"],
            "UNCERTAIN_MISSING_TEMPERATURE",
        )
        self.assertIn("ambient temperature was not provided", r_missing_temp["explanation"].lower())

        # 6. Indoor AC with outdoor weather estimates (34°C / 82% RH from OPENWEATHER + TEQS 51.5)
        r_ac_ow = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_AC",
            "environmental_data_source": "OPENWEATHER",
            "temperature_c": 34.0,
            "humidity_pct": 82.0,
            "experimental_teqs_score": 51.5,
        }).json()
        self.assertIn("RULE_ENV_INDOOR_AC", r_ac_ow["applied_rules"])
        self.assertIn("RULE_ENV_OUTDOOR_DISCLAIMER", r_ac_ow["applied_rules"])
        self.assertNotIn("RULE_ENV_HEAT_HUMIDITY", r_ac_ow["applied_rules"])
        self.assertNotIn("RULE_TEQS_CONSTRAINED", r_ac_ow["applied_rules"])
        self.assertEqual(
            r_ac_ow["validated_input_context"]["thermal_assessment_status"],
            "UNCERTAIN_OUTDOOR_ESTIMATE_FOR_INDOOR",
        )
        self.assertEqual(
            r_ac_ow["validated_input_context"]["teqs_validation_status"],
            "SUPPRESSED_OUTDOOR_ESTIMATE_FOR_INDOOR",
        )

    def test_short_workout_in_hot_conditions_no_contradiction(self):
        """Verify Task 2: short moderate session in hot conditions separates carb vs hydration context without contradiction."""
        resp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 35.0,
            "planned_intensity_1_10": 6.0,
            "environment_type": "OUTDOOR",
            "environmental_data_source": "MANUAL",
            "temperature_c": 32.0,
            "humidity_pct": 75.0,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("RULE_DURATION_SHORT", data["applied_rules"])
        self.assertIn("RULE_ENV_HEAT_HUMIDITY", data["applied_rules"])

        during_text = " ".join(data["during_workout_guidance"]["guidance"]).lower()
        self.assertIn("carbohydrate context", during_text)
        self.assertIn("without requiring intra-workout carbohydrate fueling", during_text)
        self.assertNotIn("without requiring intra-workout carbohydrate or electrolyte", during_text)

        domains = data["validated_input_context"]["separated_context_domains"]
        self.assertEqual(domains["carbohydrate_timing_context"], "brief_moderate_endogenous_stores_adequate")
        self.assertEqual(domains["hydration_context"], "elevated_sweat_replacement_to_thirst")

    def test_indoor_non_ac_with_openweather_does_not_treat_outdoor_as_indoor_measured(self):
        """Verify Task 3: INDOOR_NON_AC with OPENWEATHER reports indoor uncertainty and blocks outdoor TEQS/heat rules."""
        resp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "INDOOR_NON_AC",
            "environmental_data_source": "OPENWEATHER",
            "temperature_c": 33.0,
            "humidity_pct": 80.0,
            "experimental_teqs_score": 49.0,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertNotIn("RULE_ENV_HEAT_HUMIDITY", data["applied_rules"])
        self.assertNotIn("RULE_TEQS_CONSTRAINED", data["applied_rules"])
        self.assertIn("RULE_ENV_OUTDOOR_DISCLAIMER", data["applied_rules"])
        self.assertEqual(
            data["validated_input_context"]["thermal_assessment_status"],
            "UNCERTAIN_OUTDOOR_ESTIMATE_FOR_INDOOR",
        )
        self.assertEqual(
            data["validated_input_context"]["teqs_validation_status"],
            "SUPPRESSED_OUTDOOR_ESTIMATE_FOR_INDOOR",
        )
        self.assertIn(
            "outdoor temperature is not treated as measured indoor temperature",
            data["explanation"].lower(),
        )

    def test_stale_environmental_data_reports_uncertainty(self):
        """Verify Task 3: stale environmental readings (>60 min) report uncertainty instead of triggering heat rules."""
        resp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "OUTDOOR",
            "environmental_data_source": "SENSOR",
            "environmental_data_age_minutes": 95.0,
            "temperature_c": 33.0,
            "humidity_pct": 80.0,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertNotIn("RULE_ENV_HEAT_HUMIDITY", data["applied_rules"])
        self.assertEqual(
            data["validated_input_context"]["thermal_assessment_status"],
            "UNCERTAIN_STALE_ENVIRONMENTAL_DATA",
        )
        self.assertIn("stale (95 minutes old)", data["explanation"].lower())

    def test_zero_celsius_formatting_and_75_min_wording(self):
        """Verify Task 5: 0.0°C never displays as N/A and 75.0 min wording says '75 minutes or longer'."""
        resp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 75.0,
            "planned_intensity_1_10": 7.0,
            "environment_type": "OUTDOOR",
            "environmental_data_source": "MANUAL",
            "temperature_c": 0.0,
            "humidity_pct": 75.0,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("0.0°C", data["explanation"])
        self.assertNotIn("N/A°C", data["explanation"])
        self.assertIn("RULE_DURATION_EXTENDED", data["applied_rules"])
        during_text = " ".join(data["during_workout_guidance"]["guidance"])
        self.assertIn("75 minutes or longer (≥ 75 minutes)", during_text)
        self.assertNotIn("exceeding 75 minutes", during_text)

    def test_duration_and_intensity_context(self):
        """Verify short vs extended duration and high intensity contextual rule differentiation."""
        # Short session (30 min)
        short_resp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 30.0,
            "planned_intensity_1_10": 5.0,
        })
        self.assertEqual(short_resp.status_code, 200)
        self.assertIn("RULE_DURATION_SHORT", short_resp.json()["applied_rules"])
        during_short = " ".join(short_resp.json()["during_workout_guidance"]["guidance"])
        self.assertIn("plain water", during_short.lower())

        # Extended session (90 min) with high intensity (9.0)
        extended_resp = self.client.post("/api/v1/timing/evaluate", json={
            "planned_duration_min": 90.0,
            "planned_intensity_1_10": 9.0,
        })
        self.assertEqual(extended_resp.status_code, 200)
        self.assertIn("RULE_DURATION_EXTENDED", extended_resp.json()["applied_rules"])
        self.assertIn("RULE_INTENSITY_HIGH", extended_resp.json()["applied_rules"])
        during_ext = " ".join(extended_resp.json()["during_workout_guidance"]["guidance"])
        self.assertIn("carbohydrate", during_ext.lower())

    def test_meal_proximity_and_recovery_context(self):
        """Verify fasted vs recent meal proximity and RULE_RECOVERY_REDUCED trigger."""
        # Fasted + low sleep
        payload_fasted = {
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "pre_workout_meal_timing_category": "FASTED_OR_EMPTY",
            "sleep_hours": 5.0,
            "readiness_1_5": 2.0,
        }
        resp1 = self.client.post("/api/v1/timing/evaluate", json=payload_fasted)
        self.assertEqual(resp1.status_code, 200)
        data1 = resp1.json()
        self.assertIn("RULE_MEAL_FASTED_OR_REMOTE", data1["applied_rules"])
        self.assertIn("RULE_RECOVERY_REDUCED", data1["applied_rules"])
        self.assertNotIn("RULE_RECOVERY_DEPRECATED", data1["applied_rules"])
        # Verify legacy key still exists in TIMING_RULES catalog for backward compatibility
        self.assertIn("RULE_RECOVERY_REDUCED", TIMING_RULES)
        self.assertIn("RULE_RECOVERY_DEPRECATED", TIMING_RULES)
        pre1 = " ".join(data1["pre_workout_guidance"]["guidance"])
        self.assertIn("fasted", pre1.lower())

        # Recent meal (< 1 hour)
        payload_recent = {
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "pre_workout_meal_timing_category": "LESS_THAN_1_HOUR",
        }
        resp2 = self.client.post("/api/v1/timing/evaluate", json=payload_recent)
        self.assertEqual(resp2.status_code, 200)
        self.assertIn("RULE_MEAL_RECENT", resp2.json()["applied_rules"])
        pre2 = " ".join(resp2.json()["pre_workout_guidance"]["guidance"])
        self.assertIn("gastric comfort", pre2.lower())

    def test_experimental_teqs_score_handling(self):
        """Verify TEQS scores below 60 trigger alert while strictly maintaining unvalidated tag."""
        payload = {
            "planned_duration_min": 60.0,
            "planned_intensity_1_10": 7.0,
            "experimental_teqs_score": 48.5,
        }
        resp = self.client.post("/api/v1/timing/evaluate", json=payload)
        self.assertEqual(resp.status_code, 200)

        data = resp.json()
        self.assertIn("RULE_TEQS_CONSTRAINED", data["applied_rules"])
        self.assertEqual(data["validated_input_context"]["teqs_validation_status"], "EXPERIMENTAL_UNVALIDATED")
        self.assertIn("EXPERIMENTAL_UNVALIDATED", data["explanation"])
        self.assertIn("not a clinical threshold", data["explanation"])

    def test_no_unsupported_precise_quantities(self):
        """Verify that guidance text never fabricates precise fluid volumes, grams, or calorie prescriptions."""
        test_cases = [
            {"planned_duration_min": 40.0, "planned_intensity_1_10": 5.0},
            {"planned_duration_min": 90.0, "planned_intensity_1_10": 9.0, "temperature_c": 33.0, "humidity_pct": 80.0},
            {"planned_duration_min": 60.0, "planned_intensity_1_10": 8.0, "pre_workout_meal_timing_category": "FASTED_OR_EMPTY"},
            {"planned_duration_min": 35.0, "planned_intensity_1_10": 6.0, "temperature_c": 32.0, "humidity_pct": 78.0, "environment_type": "OUTDOOR"},
        ]

        forbidden_patterns = [
            re.compile(r"\b\d+\s*ml\b", re.IGNORECASE),
            re.compile(r"\b\d+\s*liters?\b", re.IGNORECASE),
            re.compile(r"\b\d+\s*g\s+protein\b", re.IGNORECASE),
            re.compile(r"\b\d+\s*grams?\b", re.IGNORECASE),
            re.compile(r"\b\d+\s*kcal\b", re.IGNORECASE),
            re.compile(r"\b\d+\s*calories\b", re.IGNORECASE),
            re.compile(r"\bcreatine\b", re.IGNORECASE),
            re.compile(r"\bpre-workout\s+supplement\b", re.IGNORECASE),
        ]

        for tc in test_cases:
            resp = self.client.post("/api/v1/timing/evaluate", json=tc)
            self.assertEqual(resp.status_code, 200)
            data = resp.json()

            all_guidance_texts = (
                data["pre_workout_guidance"]["guidance"]
                + data["during_workout_guidance"]["guidance"]
                + data["post_workout_guidance"]["guidance"]
            )

            for text in all_guidance_texts:
                for pat in forbidden_patterns:
                    match = pat.search(text)
                    self.assertIsNone(
                        match,
                        f"Found forbidden prescriptive pattern '{pat.pattern}' in guidance: '{text}'"
                    )


if __name__ == "__main__":
    unittest.main()
