"""
tests/test_teqs_v2.py

Tests for the EXPERIMENTAL TEQS V2 scaffold (component decomposition + caution flags).
All values are uncalibrated development placeholders; these tests pin the scaffold's logic,
not any validated sports-science claim. Synthetic fixtures only.
"""

import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.teqs_v2 import (
    CAUTION_THRESHOLD,
    component_scores,
    caution_flags,
    evaluate_v2,
)


class TestTEQSV2Unit(unittest.TestCase):
    def test_component_scores_split_env_and_readiness(self):
        subscores = {
            "temperature": 40.0,
            "humidity": 50.0,
            "air_quality": 60.0,
            "sleep_duration": 90.0,
            "sleep_quality": 80.0,
            "mood_readiness": 100.0,
        }
        teqs_c, teqs_r = component_scores(subscores)
        self.assertEqual(teqs_c, 50.0)  # (40+50+60)/3
        self.assertEqual(teqs_r, 90.0)  # (90+80+100)/3

    def test_masking_flag_when_good_readiness_hides_bad_environment(self):
        # Strong readiness + weak environment -> acceptable V1 mean but a limiting domain.
        teqs_c, teqs_r = 40.0, 95.0
        overall = (teqs_c + teqs_r) / 2  # 67.5, looks "acceptable"
        flags = caution_flags(overall, teqs_c, teqs_r)
        self.assertIn("ENVIRONMENT_LIMITING", flags)
        self.assertIn("MASKING_RISK", flags)
        self.assertNotIn("READINESS_LIMITING", flags)

    def test_no_flags_when_both_domains_strong(self):
        teqs_c, teqs_r = 80.0, 85.0
        flags = caution_flags((teqs_c + teqs_r) / 2, teqs_c, teqs_r)
        self.assertEqual(flags, [])

    def test_severe_flag_below_severe_threshold(self):
        flags = caution_flags(20.0, 20.0, 25.0)
        self.assertIn("ENVIRONMENT_SEVERELY_LIMITING", flags)
        self.assertIn("READINESS_SEVERELY_LIMITING", flags)
        # Overall is low, so masking is NOT claimed (the single score already shows trouble).
        self.assertNotIn("MASKING_RISK", flags)

    def test_evaluate_v2_shape_and_version(self):
        out = evaluate_v2(60.0, {"temperature": 50.0, "humidity": 50.0, "air_quality": 50.0,
                                 "sleep_duration": 70.0, "sleep_quality": 70.0, "mood_readiness": 70.0})
        self.assertEqual(set(out), {"teqs_c", "teqs_r", "caution_flags", "teqs_version"})
        self.assertTrue(out["teqs_version"].startswith("v2-experimental"))


class TestTEQSV2Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_evaluate_exposes_components_and_flags(self):
        # Hot/humid environment + under-recovered athlete: both domains should be limiting.
        payload = {
            "temperature_c": 36.0,
            "humidity_pct": 90.0,
            "air_quality_index": 160.0,
            "sleep_hours": 4.0,
            "sleep_quality_1_5": 2.0,
            "mood_readiness_1_5": 2.0,
        }
        resp = self.client.post("/api/v1/teqs/evaluate", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("teqs_c", data)
        self.assertIn("teqs_r", data)
        self.assertIsInstance(data["caution_flags"], list)
        self.assertTrue(data["teqs_version"].startswith("v2-experimental"))
        self.assertTrue(data["teqs_c"] < CAUTION_THRESHOLD)
        self.assertTrue(data["teqs_r"] < CAUTION_THRESHOLD)

    def test_backward_compatible_fields_still_present(self):
        payload = {
            "temperature_c": 27.0,
            "humidity_pct": 60.0,
            "air_quality_index": 20.0,
            "sleep_hours": 8.0,
            "sleep_quality_1_5": 5.0,
            "mood_readiness_1_5": 5.0,
        }
        data = self.client.post("/api/v1/teqs/evaluate", json=payload).json()
        # V1 contract intact.
        for key in ("overall_teqs_score", "environmental_subscores", "readiness_subscores",
                    "main_limiters", "short_explanations", "model_status"):
            self.assertIn(key, data)
        # A perfectly optimal input raises no caution flags.
        self.assertEqual(data["caution_flags"], [])


if __name__ == "__main__":
    unittest.main()
