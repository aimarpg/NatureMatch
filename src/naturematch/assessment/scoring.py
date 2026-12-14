"""Score current station conditions against the preferences for one activity."""

import math
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from naturematch.common.models import Assessment, Observation, Quality

from .config import Metric, Place, Profile

# (expected unit, maximum age in seconds, minimum plausible value, maximum plausible value)
METRICS: dict[Metric, tuple[str, int, float, float]] = {
    "noise": ("ADC counts", 120, 0, 4095),
    "light": ("ADC counts", 120, 0, 4095),
    "occupancy": ("people", 600, 0, math.inf),
    "temperature": ("C", 120, -40, 80),
    "humidity": ("%", 120, 0, 100),
}

FactorStatus = Literal[
    "used", "missing", "stale", "invalid", "future", "unexpected_unit", "simulated", "not_simulated"
]


class Factor(BaseModel):
    observation: Observation | None
    status: FactorStatus
    suitability: float | None = None
    weight: float


class PlaceAssessment(Assessment):
    station_id: str
    name: str
    simulated: bool
    provisional: bool = False
    accessibility: Literal["unknown"] = "unknown"
    status: Literal["suitable", "below_threshold", "insufficient_data"]
    factors: dict[Metric, Factor]


class Recommendation(BaseModel):
    activity: str
    demo: bool
    comparison: bool = False
    recommended_place_id: str | None
    assessments: list[PlaceAssessment]
    limitations: tuple[str, str] = (
        "Occupancy is an estimate for the monitored area.",
        "Sound and light use relative raw sensor readings.",
    )


def timestamp(observation: Observation) -> datetime:
    # Historical observations without an offset are interpreted as UTC by storage.
    return observation.ts.replace(tzinfo=UTC) if observation.ts.tzinfo is None else observation.ts


def factor_status(
    metric: Metric, observation: Observation | None, now: datetime, demo: bool
) -> FactorStatus:
    if observation is None:
        return "missing"
    if observation.quality in (Quality.MISSING, Quality.STALE, Quality.INVALID):
        return observation.quality.value
    if observation.value is None:
        return "missing"
    unit, max_age, low, high = METRICS[metric]
    if observation.unit != unit:
        return "unexpected_unit"
    value = observation.value
    if not math.isfinite(value) or not low <= value <= high:
        return "invalid"
    if metric == "occupancy" and not value.is_integer():
        return "invalid"
    age = now - timestamp(observation)
    if age < timedelta(0):
        return "future"
    if age > timedelta(seconds=max_age):
        return "stale"
    if observation.quality == Quality.SIMULATED and not demo:
        return "simulated"
    if demo and observation.quality != Quality.SIMULATED:
        return "not_simulated"
    return "used"


def fit(value: float, curve: tuple[float, float, float, float]) -> float:
    low, preferred_low, preferred_high, high = curve
    if preferred_low <= value <= preferred_high:
        return 1.0
    if value <= low or value >= high:
        return 0.0
    if value < preferred_low:
        return (value - low) / (preferred_low - low)
    return (high - value) / (high - preferred_high)


def assess(
    place: Place, profile: Profile, activity: str, observations: list[Observation], now: datetime,
    *, skip_stale_occupancy: bool = False,
) -> PlaceAssessment:
    readings = {reading.metric: reading for reading in observations}
    factors = {}
    reasons = []
    used_times = []
    weighted_fit = 0.0
    total_weight = 0.0
    skipped_occupancy = False
    for metric, rule in profile.rules.items():
        observation = readings.get(metric)
        status = factor_status(metric, observation, now, place.demo)
        suitability = None
        if status == "used" and observation is not None and observation.value is not None:
            suitability = fit(observation.value, rule.curve)
            weighted_fit += suitability * rule.weight
            total_weight += rule.weight
            used_times.append(timestamp(observation))
            reasons.append(
                f"{metric}: {observation.value:g} {observation.unit} "
                f"({suitability:.0%} fit for the activity)"
            )
        elif skip_stale_occupancy and metric == "occupancy" and status == "stale":
            skipped_occupancy = True
            reasons.append("occupancy: stale, excluded from score")
        else:
            reasons.append(f"{metric}: {status.replace('_', ' ')}")
        factors[metric] = Factor(
            observation=observation, status=status, suitability=suitability, weight=rule.weight
        )

    if not used_times or len(used_times) + int(skipped_occupancy) != len(profile.rules):
        score = None
        assessment_status = "insufficient_data"
    else:
        score = round(100 * weighted_fit / total_weight, 2)
        assessment_status = "suitable" if score >= profile.minimum_score else "below_threshold"

    return PlaceAssessment(
        place_id=place.id,
        station_id=place.station_id,
        name=place.name,
        simulated=place.demo,
        provisional=skipped_occupancy and score is not None,
        activity=activity,
        status=assessment_status,
        suitable=assessment_status == "suitable",
        score=score,
        reasons=reasons,
        measured_at=min(used_times, default=None),
        factors=factors,
    )


def rank(
    activity: str, demo: bool, assessments: list[PlaceAssessment], *, comparison: bool = False,
) -> Recommendation:
    ordered = sorted(
        assessments,
        key=lambda result: (
            result.score is None,
            -result.score if result.score is not None else 0,
            result.place_id,
        ),
    )
    winner = next((result.place_id for result in ordered if result.suitable), None)
    return Recommendation(
        activity=activity, demo=demo, comparison=comparison,
        recommended_place_id=winner, assessments=ordered,
    )
