"""Score current station conditions against the preferences for one activity."""

import math
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from naturematch.common.models import Assessment, Observation, Quality

from .config import Metric, Place, Profile

# (expected unit, age for the last-known label in seconds, minimum value, maximum value)
METRICS: dict[Metric, tuple[str, int, float, float]] = {
    "noise": ("ADC counts", 120, 0, 4095),
    "light": ("ADC counts", 120, 0, 4095),
    "occupancy": ("people", 600, 0, math.inf),
    "temperature": ("C", 120, -40, 80),
    "humidity": ("%", 120, 0, 100),
}

FactorStatus = Literal[
    "used", "missing", "invalid", "future", "unexpected_unit", "simulated", "not_simulated"
]


class Factor(BaseModel):
    observation: Observation | None
    status: FactorStatus
    suitability: float | None = None
    weight: float
    last_known: bool = False


class PlaceAssessment(Assessment):
    station_id: str
    name: str
    simulated: bool
    provisional: bool = False
    accessibility: Literal["unknown"] = "unknown"
    status: Literal["suitable", "insufficient_data"]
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
    if observation.quality in (Quality.MISSING, Quality.INVALID):
        return observation.quality.value
    if observation.value is None:
        return "missing"
    unit, _, low, high = METRICS[metric]
    if observation.unit != unit:
        return "unexpected_unit"
    value = observation.value
    if not math.isfinite(value) or not low <= value <= high:
        return "invalid"
    if metric == "occupancy" and not value.is_integer():
        return "invalid"
    if timestamp(observation) > now:
        return "future"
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
) -> PlaceAssessment:
    readings = {reading.metric: reading for reading in observations}
    factors = {}
    reasons = []
    used_times = []
    weighted_fit = 0.0
    total_weight = 0.0
    for metric, rule in profile.rules.items():
        observation = readings.get(metric)
        status = factor_status(metric, observation, now, place.demo)
        suitability = None
        last_known = False
        if status == "used" and observation is not None and observation.value is not None:
            suitability = fit(observation.value, rule.curve)
            weighted_fit += suitability * rule.weight
            total_weight += rule.weight
            observed_at = timestamp(observation)
            used_times.append(observed_at)
            age_limit = timedelta(seconds=METRICS[metric][1])
            last_known = observation.quality == Quality.STALE or now - observed_at > age_limit
            detail = f"{suitability:.0%} fit for the activity"
            if metric == "occupancy" and observation.quality == Quality.STALE:
                detail += "; last-known estimate, count needs reconciliation"
            elif last_known:
                detail += "; last-known reading"
            reasons.append(
                f"{metric}: {observation.value:g} {observation.unit} ({detail})"
            )
        else:
            reasons.append(f"{metric}: {status.replace('_', ' ')}")
        factors[metric] = Factor(
            observation=observation, status=status, suitability=suitability, weight=rule.weight,
            last_known=last_known,
        )

    scorable = len(used_times) == len(profile.rules)
    score = round(100 * weighted_fit / total_weight, 2) if scorable else None

    return PlaceAssessment(
        place_id=place.id,
        station_id=place.station_id,
        name=place.name,
        simulated=place.demo,
        provisional=scorable and any(factor.last_known for factor in factors.values()),
        activity=activity,
        status="suitable" if scorable else "insufficient_data",
        suitable=scorable,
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
