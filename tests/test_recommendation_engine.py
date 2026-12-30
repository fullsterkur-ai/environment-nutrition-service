"""
tests/test_recommendation_engine.py

Regression tests for the C4 actionable nutrition & hydration recommendation
engine, multi-workout intake allocation, and context-aware consumption feedback.
"""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_recommendation_plan_generates_targets_and_subtracts_intake():
    now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    start = now + timedelta(hours=2)
    food_time = now - timedelta(minutes=15)  # already consumed (past), inside the pre-workout window

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 75.0,
        "sleep_hours": 7.5,
        "mood_1_5": 4.0,
        "environment_type": "INDOOR_AC",
        "environmental_data_source": "MANUAL",
        "temperature_c": 22.0,
        "humidity_pct": 55.0,
        "sessions": [
            {
                "session_id": "s1",
                "name": "PPL Training",
                "workout_type": "Mixed Strength",
                "start_time_utc": start.isoformat().replace("+00:00", "Z"),
                "duration_min": 75.0,
                "planned_intensity_1_10": 8.0,
            }
        ],
        "recorded_foods": [
            {
                "id": "f1",
                "name": "White Rice (Cooked)",
                "grams": 150.0,
                "time_utc": food_time.isoformat().replace("+00:00", "Z"),
                "carbs_per_100g": 28.0,
                "protein_per_100g": 2.7,
                "fat_per_100g": 0.3,
            }
        ],
        "recorded_drinks": [
            {
                "id": "d1",
                "ml": 250,
                "count": 1,
                "drink_type": "Water",
                "time_utc": food_time.isoformat().replace("+00:00", "Z"),
            }
        ],
    }

    res = client.post("/api/v1/recommendations/plan", json=payload)
    assert res.status_code == 200
    body = res.json()
    assert body["active_session_id"] == "s1"
    assert body["recommended_active_phase"] == "Before"
    assert body["plan_updated"] is True
    assert body["scientific_metadata"]["unvalidated_predictions_used_for_dosing"] is False

    pre_targets = body["phases"]["Before"]["targets"]
    pre_carbs = next(t for t in pre_targets if t["nutrient"] == "carbs")
    assert pre_carbs["consumed_amount"] == 42.0
    assert pre_carbs["remaining_amount"] == round(pre_carbs["planned_amount"] - 42.0, 1)
    assert pre_carbs["status"] == "partial"

    pre_fluid = next(t for t in pre_targets if t["nutrient"] == "fluid")
    assert pre_fluid["consumed_amount"] == 250.0


def test_heavy_lasagna_close_to_workout_triggers_amber_caution_and_suppresses_pre_solids():
    now = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)
    start = now + timedelta(minutes=45)

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 72.0,
        "environment_type": "INDOOR_NON_AC",
        "environmental_data_source": "OPENWEATHER",
        "temperature_c": 31.0,
        "humidity_pct": 78.0,
        "sessions": [
            {
                "session_id": "s-lasagna",
                "name": "Heavy Lower Body",
                "workout_type": "Strength",
                "start_time_utc": start.isoformat().replace("+00:00", "Z"),
                "duration_min": 60.0,
                "planned_intensity_1_10": 8.0,
            }
        ],
        "recorded_foods": [
            {
                "id": "f-lasagna",
                "name": "Lasagna",
                "grams": 420.0,
                "time_utc": (now - timedelta(minutes=10)).isoformat().replace("+00:00", "Z"),
                "carbs_per_100g": 15.0,
                "protein_per_100g": 11.0,
                "fat_per_100g": 9.0,
            }
        ],
        "recorded_drinks": [],
    }

    res = client.post("/api/v1/recommendations/plan", json=payload)
    assert res.status_code == 200
    body = res.json()

    rules = [f["rule_id"] for f in body["consumption_feedback"]]
    assert "RULE_INTAKE_HEAVY_PRE_WORKOUT" in rules
    caution = next(
        f for f in body["consumption_feedback"] if f["rule_id"] == "RULE_INTAKE_HEAVY_PRE_WORKOUT"
    )
    assert caution["severity"] == "warning"

    # Pre-workout solid carbs should be suppressed (not tell athlete to eat even more!)
    pre_carbs = [t for t in body["phases"]["Before"]["targets"] if t["nutrient"] == "carbs"]
    assert len(pre_carbs) == 0

    # Outdoor OpenWeather estimate must NOT falsely claim verified indoor gym temperature
    assert body["scientific_metadata"]["verified_warm_environment"] is False


def test_multiple_same_day_workouts_do_not_double_count_intake_and_ors_warns():
    now = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)
    s1_start = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    s2_start = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 70.0,
        "environment_type": "OUTDOOR",
        "environmental_data_source": "MANUAL",
        "temperature_c": 30.0,
        "humidity_pct": 75.0,
        "sessions": [
            {
                "session_id": "am1",
                "name": "Morning Lift",
                "workout_type": "Strength",
                "start_time_utc": s1_start.isoformat().replace("+00:00", "Z"),
                "duration_min": 60.0,
                "planned_intensity_1_10": 7.5,
            },
            {
                "session_id": "am2",
                "name": "Conditioning",
                "workout_type": "Conditioning",
                "start_time_utc": s2_start.isoformat().replace("+00:00", "Z"),
                "duration_min": 60.0,
                "planned_intensity_1_10": 8.0,
            },
        ],
        "recorded_foods": [
            {
                "id": "banana-1",
                "name": "Banana",
                "grams": 200.0,
                "time_utc": datetime(2026, 12, 4, 7, 15, tzinfo=timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
                "carbs_per_100g": 23.0,
                "protein_per_100g": 1.1,
                "fat_per_100g": 0.3,
            }
        ],
        "recorded_drinks": [
            {
                "id": "ors-1",
                "ml": 250,
                "count": 1,
                "drink_type": "ORS",
                "time_utc": datetime(2026, 12, 4, 7, 20, tzinfo=timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            }
        ],
    }

    res = client.post("/api/v1/recommendations/plan", json=payload)
    assert res.status_code == 200
    body = res.json()

    assert body["scientific_metadata"]["multi_workout_day"] is True
    # Total carbs consumed across all targets cannot exceed the 46g actually eaten
    total_allocated_carbs = sum(
        t["consumed_amount"] for t in body["all_targets"] if t["nutrient"] == "carbs"
    )
    assert total_allocated_carbs <= 46.01

    # ORS notice should appear
    assert any(f["rule_id"] == "RULE_FLUID_ORS_NOTICE" for f in body["consumption_feedback"])


def test_confirmed_today_ml_uses_asia_colombo_local_day_not_utc_day():
    """Early-morning Colombo trainers: 'today's fluid' must reset at local midnight
    (Asia/Colombo, UTC+5:30), not at 05:30 local (UTC midnight).

    now = 2026-12-05 00:30 UTC = 2026-12-05 06:00 Colombo.
    - drink A 2026-12-04 23:30 UTC = 2026-12-05 05:00 Colombo -> SAME local day -> counted.
    - drink B 2026-12-04 16:00 UTC = 2026-12-04 21:30 Colombo -> previous local day -> excluded.
    Under the old UTC-date logic both fall on 2026-12-04 and would be wrongly excluded (total 0).
    """
    now = datetime(2026, 12, 5, 0, 30, tzinfo=timezone.utc)
    start = datetime(2026, 12, 5, 2, 0, tzinfo=timezone.utc)
    drink_a = datetime(2026, 12, 4, 23, 30, tzinfo=timezone.utc)
    drink_b = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 70.0,
        "environment_type": "INDOOR_NON_AC",
        "environmental_data_source": "MANUAL",
        "sessions": [
            {
                "session_id": "early",
                "name": "Early Lift",
                "workout_type": "Strength",
                "start_time_utc": start.isoformat().replace("+00:00", "Z"),
                "duration_min": 60.0,
                "planned_intensity_1_10": 7.5,
            }
        ],
        "recorded_foods": [],
        "recorded_drinks": [
            {
                "id": "a",
                "ml": 500,
                "count": 1,
                "drink_type": "Water",
                "time_utc": drink_a.isoformat().replace("+00:00", "Z"),
            },
            {
                "id": "b",
                "ml": 999,
                "count": 1,
                "drink_type": "Water",
                "time_utc": drink_b.isoformat().replace("+00:00", "Z"),
            },
        ],
    }

    res = client.post("/api/v1/recommendations/plan", json=payload)
    assert res.status_code == 200
    body = res.json()
    # Only drink A (same Colombo day) is counted; drink B (previous Colombo day) excluded.
    assert body["hydration_summary"]["confirmed_today_ml"] == 500


def test_clearly_future_food_is_not_credited_as_already_consumed():
    """A meal logged hours in the future (e.g. a planned pre-meal) must not mark a
    target as already consumed (§7.7). Clock-skew-sized futures still count elsewhere."""
    now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    start = now + timedelta(hours=4)
    future_food = now + timedelta(hours=3)  # well beyond the 30-min skew tolerance

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 75.0,
        "environment_type": "INDOOR_AC",
        "environmental_data_source": "MANUAL",
        "sessions": [
            {
                "session_id": "s1",
                "name": "PPL",
                "workout_type": "Strength",
                "start_time_utc": start.isoformat().replace("+00:00", "Z"),
                "duration_min": 75.0,
                "planned_intensity_1_10": 8.0,
            }
        ],
        "recorded_foods": [
            {
                "id": "planned-meal",
                "name": "Banana & toast",
                "grams": 150.0,  # small enough not to trigger heavy-pre-meal suppression
                "time_utc": future_food.isoformat().replace("+00:00", "Z"),
                "carbs_per_100g": 30.0,
                "protein_per_100g": 5.0,
            }
        ],
        "recorded_drinks": [],
    }

    res = client.post("/api/v1/recommendations/plan", json=payload)
    assert res.status_code == 200
    body = res.json()
    pre_carbs = next(
        t for t in body["all_targets"] if t["nutrient"] == "carbs" and t["phase"] == "Before"
    )
    # The future meal falls inside the pre-workout window but has not been eaten yet.
    assert pre_carbs["consumed_amount"] == 0.0
    assert pre_carbs["status"] == "pending"


def test_missing_macros_are_flagged_not_silently_zero():
    """Foods logged without carbohydrate/protein composition are surfaced in research
    metadata rather than silently counted as zero (§7.2)."""
    now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    start = now + timedelta(hours=2)

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 70.0,
        "environment_type": "INDOOR_AC",
        "environmental_data_source": "MANUAL",
        "sessions": [
            {
                "session_id": "s1",
                "name": "PPL",
                "workout_type": "Strength",
                "start_time_utc": start.isoformat().replace("+00:00", "Z"),
                "duration_min": 60.0,
                "planned_intensity_1_10": 7.5,
            }
        ],
        "recorded_foods": [
            {
                "id": "unknown-macro",
                "name": "Home-cooked curry",
                "grams": 250.0,
                "time_utc": (now - timedelta(minutes=30)).isoformat().replace("+00:00", "Z"),
                # carbs/protein per 100g deliberately omitted (unknown composition)
            }
        ],
        "recorded_drinks": [],
    }

    res = client.post("/api/v1/recommendations/plan", json=payload)
    assert res.status_code == 200
    body = res.json()
    meta = body["scientific_metadata"]
    assert meta["incomplete_nutrition_entries"] == ["unknown-macro"]
    assert meta["nutrition_totals_may_understate"] is True

    # Conservative handling in the ACTUAL logic (not only metadata): the pre-carb target
    # overlapped by the unmeasured food gets a plain-language, non-technical action, and
    # is dropped from the confident "Xg carbs remaining" summary (the measured fluid
    # target is unaffected and may still show its remaining amount).
    pre_carbs = next(
        t for t in body["all_targets"] if t["target_id"] == "s1-pre-carbs"
    )
    assert "couldn't measure" in pre_carbs["action_summary"]
    before_summary = body["phases"]["Before"]["summary"].lower()
    assert "carbs" not in before_summary  # not pushing a confident extra carb dose
    # The numeric target is preserved untouched for research/export.
    assert pre_carbs["remaining_amount"] > 0
    # No technical jargon leaks into the athlete-facing text.
    assert "none" not in pre_carbs["action_summary"].lower()
    assert "macro" not in before_summary


def _load_payload(predicted_rpe, duration_min=75.0, intensity=7.5):
    now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    start = now + timedelta(hours=2)
    session = {
        "session_id": "s1",
        "name": "PPL",
        "workout_type": "Strength",
        "start_time_utc": start.isoformat().replace("+00:00", "Z"),
        "duration_min": duration_min,
        "planned_intensity_1_10": intensity,
    }
    if predicted_rpe is not None:
        session["predicted_session_rpe"] = predicted_rpe
    return {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 75.0,
        "environment_type": "INDOOR_AC",
        "environmental_data_source": "MANUAL",
        "temperature_c": 22.0,
        "sessions": [session],
        "recorded_foods": [],
        "recorded_drinks": [],
    }


def test_predicted_session_load_uses_rpe_times_minutes_and_never_changes_doses():
    """Approved formula: Predicted Session Load (AU) = predicted RPE x planned MINUTES.
    It is recorded context only and must never move the evidence-based gram doses (§2, §7.4)."""
    high = client.post("/api/v1/recommendations/plan", json=_load_payload(9.0, duration_min=75.0)).json()
    low = client.post("/api/v1/recommendations/plan", json=_load_payload(3.0, duration_min=75.0)).json()

    # 9 x 75 = 675 AU ; 3 x 75 = 225 AU
    assert high["scientific_metadata"]["predicted_session_load"] == 675.0
    assert low["scientific_metadata"]["predicted_session_load"] == 225.0
    assert high["scientific_metadata"]["predicted_session_load_unit"] == "AU_RPE_x_min"
    assert high["scientific_metadata"]["predicted_session_rpe_used"] is True

    # Doses are identical regardless of predicted RPE: predictions never drive dosing.
    def _dose(body, tid):
        return next(t["planned_amount"] for t in body["all_targets"] if t["target_id"] == tid)

    for tid in ("s1-post-protein", "s1-post-carbs", "s1-pre-carbs"):
        assert _dose(high, tid) == _dose(low, tid)
    assert high["scientific_metadata"]["unvalidated_predictions_used_for_dosing"] is False


def test_recovery_priority_follows_planned_demand_not_predicted_rpe():
    """Recovery emphasis uses the planned high-demand rule (duration/intensity), not an
    unvalidated predicted-load threshold."""
    # Long planned session -> elevated even with LOW predicted RPE.
    long_low = client.post(
        "/api/v1/recommendations/plan", json=_load_payload(3.0, duration_min=75.0, intensity=6.0)
    ).json()
    assert long_low["scientific_metadata"]["recovery_priority"] == "elevated"
    assert "longer or harder" in " ".join(long_low["phases"]["After"]["qualitative_tips"]).lower()

    # Short, easy planned session -> standard even with HIGH predicted RPE.
    short_high = client.post(
        "/api/v1/recommendations/plan", json=_load_payload(9.0, duration_min=45.0, intensity=6.0)
    ).json()
    assert short_high["scientific_metadata"]["recovery_priority"] == "standard"
    assert "longer or harder" not in " ".join(short_high["phases"]["After"]["qualitative_tips"]).lower()


def test_future_planned_drink_today_is_not_counted_as_consumed():
    """A drink dated later today (a plan) must not inflate 'confirmed today' fluid (§7.2/§7.7)."""
    now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    start = now + timedelta(hours=2)
    past = now - timedelta(hours=1)
    future = now + timedelta(hours=3)  # still the same Colombo day, but not yet drunk

    payload = {
        "now_utc": now.isoformat().replace("+00:00", "Z"),
        "body_weight_kg": 70.0,
        "environment_type": "INDOOR_AC",
        "environmental_data_source": "MANUAL",
        "sessions": [
            {
                "session_id": "s1",
                "name": "PPL",
                "workout_type": "Strength",
                "start_time_utc": start.isoformat().replace("+00:00", "Z"),
                "duration_min": 60.0,
                "planned_intensity_1_10": 7.5,
            }
        ],
        "recorded_foods": [],
        "recorded_drinks": [
            {"id": "past", "ml": 400, "count": 1, "drink_type": "Water",
             "time_utc": past.isoformat().replace("+00:00", "Z")},
            {"id": "future", "ml": 999, "count": 1, "drink_type": "Water",
             "time_utc": future.isoformat().replace("+00:00", "Z")},
        ],
    }

    body = client.post("/api/v1/recommendations/plan", json=payload).json()
    assert body["hydration_summary"]["confirmed_today_ml"] == 400


def test_predicted_load_absent_is_safe_fallback():
    body = client.post(
        "/api/v1/recommendations/plan", json=_load_payload(None, duration_min=60.0, intensity=6.0)
    ).json()
    assert body["scientific_metadata"]["predicted_session_rpe_used"] is False
    assert body["scientific_metadata"]["predicted_session_load"] is None
    assert body["scientific_metadata"]["recovery_priority"] == "standard"


def test_an_allergy_covers_what_is_made_from_the_food():
    now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)

    def protein_foods(**diet):
        payload = {
            "now_utc": now.isoformat(),
            "sessions": [
                {
                    "session_id": "s1",
                    "start_time_utc": (now + timedelta(hours=2)).isoformat(),
                    "duration_min": 60.0,
                    "planned_intensity_1_10": 7.0,
                }
            ],
            **diet,
        }
        res = client.post("/api/v1/recommendations/plan", json=payload)
        assert res.status_code == 200
        return " ".join(
            food
            for target in res.json()["phases"]["After"]["targets"]
            if target["nutrient"] == "protein"
            for food in target["suggested_options"]
        )

    assert "Tuna" in protein_foods()
    assert "Tuna" not in protein_foods(allergies="seafood")
    # Vegetarian moves whey into the first four suggestions.
    assert "Whey" in protein_foods(dietary_preferences="vegetarian")
    milk = protein_foods(dietary_preferences="vegetarian", allergies="milk")
    assert "Whey" not in milk and "Yogurt" not in milk
