"""
app/services/teqs_v2.py

EXPERIMENTAL TEQS V2 scaffold — component decomposition + caution flags.

TEQS V1 collapses six sub-scores into a single equal-weighted mean. That lets a strong
readiness state mask a poor training environment (and the reverse): a comfortable gym with a
badly under-recovered athlete, or a well-rested athlete in dangerous heat, can both land on a
middling "acceptable" overall score that hides the real limiter. V2 keeps the two domains
separate as:

    TEQS-C  (Context / environmental: temperature, humidity, air quality)
    TEQS-R  (Readiness: sleep duration, sleep quality, mood/readiness)

and raises caution flags when either domain is limiting, or when the combined V1 score is
hiding a weak domain (masking).

NOT CALIBRATED. The thresholds below are transparent development placeholders for software and
explainability plumbing only. They are NOT sports-science cut-offs. Replace them with
literature- and data-calibrated values after the Dec 2026+ real-session data collection. Never
use this scaffold for real athlete clinical or load-management decisions without supervised
calibration.
"""

from typing import Dict, List, Tuple

# Which V1 sub-scores belong to each V2 domain.
ENVIRONMENT_KEYS: Tuple[str, ...] = ("temperature", "humidity", "air_quality")
READINESS_KEYS: Tuple[str, ...] = ("sleep_duration", "sleep_quality", "mood_readiness")

# DEVELOPMENT PLACEHOLDER THRESHOLDS — uncalibrated, replace after data collection.
CAUTION_THRESHOLD = 55.0  # a domain below this is treated as "limiting"
SEVERE_THRESHOLD = 35.0  # a domain below this is treated as "severely limiting"

TEQS_V2_VERSION = "v2-experimental-uncalibrated"


def _mean(values: List[float]) -> float:
    return round(sum(values) / len(values), 1) if values else 0.0


def component_scores(subscores: Dict[str, float]) -> Tuple[float, float]:
    """Return (TEQS-C, TEQS-R) from the V1 sub-scores. Missing keys are skipped."""
    teqs_c = _mean([subscores[k] for k in ENVIRONMENT_KEYS if k in subscores])
    teqs_r = _mean([subscores[k] for k in READINESS_KEYS if k in subscores])
    return teqs_c, teqs_r


def caution_flags(overall_teqs: float, teqs_c: float, teqs_r: float) -> List[str]:
    """Transparent, uncalibrated caution flags. Order: environment, readiness, then masking."""
    flags: List[str] = []

    if teqs_c < SEVERE_THRESHOLD:
        flags.append("ENVIRONMENT_SEVERELY_LIMITING")
    elif teqs_c < CAUTION_THRESHOLD:
        flags.append("ENVIRONMENT_LIMITING")

    if teqs_r < SEVERE_THRESHOLD:
        flags.append("READINESS_SEVERELY_LIMITING")
    elif teqs_r < CAUTION_THRESHOLD:
        flags.append("READINESS_LIMITING")

    # Masking: the averaged V1 score looks acceptable, but one domain is actually limiting.
    # This is the core reason V2 exists — surface the hidden limiter the single mean blurs.
    if overall_teqs >= CAUTION_THRESHOLD and min(teqs_c, teqs_r) < CAUTION_THRESHOLD:
        flags.append("MASKING_RISK")

    return flags


def evaluate_v2(overall_teqs: float, subscores: Dict[str, float]) -> Dict[str, object]:
    """Compute the experimental V2 component scores and caution flags from V1 outputs."""
    teqs_c, teqs_r = component_scores(subscores)
    return {
        "teqs_c": teqs_c,
        "teqs_r": teqs_r,
        "caution_flags": caution_flags(overall_teqs, teqs_c, teqs_r),
        "teqs_version": TEQS_V2_VERSION,
    }
