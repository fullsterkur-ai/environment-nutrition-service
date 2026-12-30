"""
app/core/timing_rules.py

Rule definitions and scientific rationales for the context-aware nutrition and hydration timing engine.
Component: Environmental Quality & Nutrition Timing Optimizer (TEQS)

Note: All rules are educational prototypes derived from general sports science principles.
They are NOT medical prescriptions or validated clinical algorithms.
"""

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class TimingRuleMetadata:
    rule_id: str
    name: str
    rationale: str
    evidence_status: str = "EDUCATIONAL_RULE_BASED"


TIMING_RULES: Dict[str, TimingRuleMetadata] = {
    "RULE_ENV_HEAT_HUMIDITY": TimingRuleMetadata(
        rule_id="RULE_ENV_HEAT_HUMIDITY",
        name="Elevated Thermal Strain Consideration",
        rationale=(
            "Provisional engineering heuristic: when measured or manually reported ambient temperature is ≥ 28°C "
            "in non-AC indoor, semi-outdoor, or outdoor environments, thermal strain and sweat losses increase "
            "(and relative humidity ≥ 70% further impairs evaporative sweat cooling). High humidity alone in cool "
            "conditions does not trigger heat guidance, and the 28°C cutoff is an unvalidated heuristic pending expert review."
        ),
    ),
    "RULE_ENV_INDOOR_AC": TimingRuleMetadata(
        rule_id="RULE_ENV_INDOOR_AC",
        name="Climate-Controlled Environment Consideration",
        rationale=(
            "Indoor air conditioning is recorded as facility provenance context. Cooler ambient sensations may blunt "
            "perceived thirst while respiratory and metabolic fluid losses continue; however, air conditioning is not "
            "assumed to guarantee a cool or safe gym without direct indoor temperature and humidity measurement."
        ),
    ),
    "RULE_ENV_OUTDOOR_DISCLAIMER": TimingRuleMetadata(
        rule_id="RULE_ENV_OUTDOOR_DISCLAIMER",
        name="Outdoor Atmospheric Estimate & Exposure Notice",
        rationale=(
            "Outdoor weather observations from OpenWeather represent regional atmospheric estimates and do not measure "
            "indoor gym microclimates. For outdoor or semi-outdoor sessions, local sun, radiant heat, and airflow "
            "may also diverge from regional station estimates."
        ),
    ),
    "RULE_DURATION_SHORT": TimingRuleMetadata(
        rule_id="RULE_DURATION_SHORT",
        name="Brief Session Carbohydrate Demand",
        rationale=(
            "Engineering heuristic for brief moderate-intensity sessions (≤ 45 minutes, intensity < 8/10): resting "
            "endogenous glycogen stores are typically sufficient without intra-workout carbohydrate fueling, while "
            "fluid intake remains guided by thirst and ambient thermal exposure."
        ),
    ),
    "RULE_DURATION_EXTENDED": TimingRuleMetadata(
        rule_id="RULE_DURATION_EXTENDED",
        name="Extended Session Glycogen and Fluid Demand",
        rationale=(
            "Provisional extended-session heuristic (≥ 75 minutes, pending expert review for resistance training): "
            "sessions of 75 minutes or longer can increase cumulative glycogen and fluid demand. Educational focus "
            "highlights optional access to easily digestible carbohydrates and proactive hydration pacing."
        ),
    ),
    "RULE_INTENSITY_HIGH": TimingRuleMetadata(
        rule_id="RULE_INTENSITY_HIGH",
        name="High Intensity Glycolytic Demand",
        rationale=(
            "Training at planned intensity ≥ 8/10 (operational engineering heuristic) increases perceived exertion "
            "and metabolic demand. Ensuring pre-workout energy availability and post-workout carbohydrate replenishment "
            "is emphasized."
        ),
    ),
    "RULE_MEAL_FASTED_OR_REMOTE": TimingRuleMetadata(
        rule_id="RULE_MEAL_FASTED_OR_REMOTE",
        name="Fasted or Remote Meal Energy Availability",
        rationale=(
            "Training fasted or >4 hours after the last meal may coincide with lower pre-session energy availability. "
            "An optional, easily tolerated carbohydrate-rich snack 30–60 minutes prior can help support training comfort "
            "if well tolerated."
        ),
    ),
    "RULE_MEAL_RECENT": TimingRuleMetadata(
        rule_id="RULE_MEAL_RECENT",
        name="Recent Meal Gastric Comfort Consideration",
        rationale=(
            "Eating a full meal <1 hour before lifting can cause gastrointestinal fullness or reflux during abdominal bracing. "
            "Prioritizing gastric comfort and avoiding heavy, fibrous, or high-fat foods immediately before exercise is suggested."
        ),
    ),
    "RULE_RECOVERY_REDUCED": TimingRuleMetadata(
        rule_id="RULE_RECOVERY_REDUCED",
        name="Sub-optimal Recovery & Sleep State",
        rationale=(
            "Provisional recovery heuristic (sleep duration < 6h or subjective readiness ≤ 2/5, pending expert review): "
            "reduced sleep or readiness may elevate perceived exertion. Athletes should emphasize foundational hydration "
            "and restorative post-workout nutrition rather than relying heavily on stimulants."
        ),
    ),
    "RULE_RECOVERY_DEPRECATED": TimingRuleMetadata(
        rule_id="RULE_RECOVERY_DEPRECATED",
        name="Sub-optimal Recovery & Sleep State (Legacy Alias)",
        rationale=(
            "Legacy rule identifier retained in catalog for backward compatibility; active evaluations emit RULE_RECOVERY_REDUCED."
        ),
    ),
    "RULE_TEQS_CONSTRAINED": TimingRuleMetadata(
        rule_id="RULE_TEQS_CONSTRAINED",
        name="Exploratory TEQS Low Score Alert",
        rationale=(
            "An exploratory TEQS score below 60/100 indicates lower prototype sub-scores. "
            "NOTE: TEQS is strictly an EXPERIMENTAL_UNVALIDATED equal-weight development index, not a validated "
            "environmental quality, clinical safety, or performance prediction threshold."
        ),
    ),
}
