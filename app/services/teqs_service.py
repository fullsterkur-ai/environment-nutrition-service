"""
app/services/teqs_service.py

TEQS scoring service reusing the baseline calculation scaffold in teqs_baseline.py.
"""

import math
from typing import List
from app.services.teqs_baseline import TEQSInputs, calculate_development_teqs
from app.schemas.teqs import (
    TEQSRequest,
    TEQSResponse,
    EnvironmentalSubscores,
    ReadinessSubscores,
)
from app.schemas.timing import EnvironmentType, EnvironmentalDataSource


class TEQSService:
    """Service to evaluate Training Environmental Quality Score (TEQS)."""

    @staticmethod
    def _generate_factor_explanations(
        req: TEQSRequest, subscores: dict, limiters: List[str]
    ) -> List[str]:
        explanations: List[str] = []

        # Readings arrive as floats, so compare against the baselines with a
        # tolerance rather than for exact equality.
        def at_baseline(value: float, baseline: float) -> bool:
            return math.isclose(value, baseline, abs_tol=0.05)

        # Temperature explanation
        if at_baseline(req.temperature_c, 27.0):
            explanations.append(
                "Temperature is at the 27.0°C prototype reference (uncalibrated placeholder sub-score: 100.0/100)."
            )
        else:
            explanations.append(
                f"Temperature is {req.temperature_c:.1f}°C, deviating from 27.0°C prototype baseline "
                f"(uncalibrated thermal sub-score: {subscores['temperature']:.1f}/100)."
            )

        # Humidity explanation
        if at_baseline(req.humidity_pct, 60.0):
            explanations.append(
                "Relative humidity is at the 60.0% prototype reference (uncalibrated placeholder sub-score: 100.0/100)."
            )
        else:
            explanations.append(
                f"Relative humidity is {req.humidity_pct:.1f}%, deviating from 60.0% prototype baseline "
                f"(uncalibrated humidity sub-score: {subscores['humidity']:.1f}/100)."
            )

        # Air quality explanation
        if req.air_quality_index <= 25.0:
            explanations.append(
                f"Air quality is within the <= 25 prototype reference (AQI {req.air_quality_index:.0f} <= 25, sub-score: {subscores['air_quality']:.1f}/100)."
            )
        else:
            explanations.append(
                f"Air Quality Index of {req.air_quality_index:.0f} exceeds 25 prototype threshold "
                f"(air quality sub-score: {subscores['air_quality']:.1f}/100)."
            )

        # Sleep duration explanation
        if req.sleep_hours >= 8.0:
            explanations.append(
                f"Sleep duration of {req.sleep_hours:.1f}h meets/exceeds 8.0h prototype reference "
                f"(sub-score: {subscores['sleep_duration']:.1f}/100)."
            )
        else:
            explanations.append(
                f"Sleep duration of {req.sleep_hours:.1f}h is below 8.0h prototype reference "
                f"(sub-score: {subscores['sleep_duration']:.1f}/100)."
            )

        # Sleep quality explanation
        explanations.append(
            f"Subjective sleep quality rated {req.sleep_quality_1_5:.1f}/5.0 "
            f"(sub-score: {subscores['sleep_quality']:.1f}/100)."
        )

        # Mood readiness explanation
        explanations.append(
            f"Subjective pre-training readiness rated {req.mood_readiness_1_5:.1f}/5.0 "
            f"(sub-score: {subscores['mood_readiness']:.1f}/100)."
        )

        # Provenance note if indoor environment uses outdoor OpenWeather estimate
        if (
            req.environment_type in (EnvironmentType.INDOOR_AC, EnvironmentType.INDOOR_NON_AC)
            and req.environmental_data_source == EnvironmentalDataSource.OPENWEATHER
        ):
            explanations.append(
                "Provenance warning: temperature and humidity come from an outdoor OpenWeather estimate and may not reflect indoor gym conditions."
            )

        # Summary limiter note
        if limiters:
            explanations.insert(
                0,
                f"Primary factor constraints reducing overall score: {', '.join(limiters)}.",
            )
        else:
            explanations.insert(
                0,
                "No limiting factor: every sub-score is at its 100/100 prototype reference.",
            )

        return explanations

    def evaluate(self, request: TEQSRequest) -> TEQSResponse:
        inputs = TEQSInputs(
            temperature_c=request.temperature_c,
            humidity_pct=request.humidity_pct,
            air_quality_index=request.air_quality_index,
            sleep_hours=request.sleep_hours,
            sleep_quality_1_5=request.sleep_quality_1_5,
            mood_readiness_1_5=request.mood_readiness_1_5,
        )

        result = calculate_development_teqs(inputs)
        subscores = result["subscores"]
        # A factor already at 100/100 cannot be reducing the score, so it is never a limiter.
        main_limiters = [name for name in result["main_limiters"] if subscores[name] < 100.0]

        env_subscores = EnvironmentalSubscores(
            temperature=subscores["temperature"],
            humidity=subscores["humidity"],
            air_quality=subscores["air_quality"],
        )

        readiness_subscores = ReadinessSubscores(
            sleep_duration=subscores["sleep_duration"],
            sleep_quality=subscores["sleep_quality"],
            mood_readiness=subscores["mood_readiness"],
        )

        short_explanations = self._generate_factor_explanations(
            request, subscores, main_limiters
        )

        return TEQSResponse(
            overall_teqs_score=result["teqs"],
            environmental_subscores=env_subscores,
            readiness_subscores=readiness_subscores,
            main_limiters=main_limiters,
            short_explanations=short_explanations,
            model_status="EXPERIMENTAL_UNVALIDATED",
            research_disclaimer=(
                "TEQS currently uses an exploratory, unvalidated equal-weight development baseline. "
                "It does NOT represent validated environmental quality, clinical safety, or athlete performance prediction. "
                "Never use for real athlete clinical or load-management decisions without supervised calibration."
            ),
        )


teqs_service = TEQSService()
