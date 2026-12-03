"""Shared data model. Every module imports from here; nothing else defines records."""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field


class Quality(StrEnum):
    OK = "ok"
    STALE = "stale"
    MISSING = "missing"
    INVALID = "invalid"
    EXPERIMENTAL = "experimental"
    SIMULATED = "simulated"


class Observation(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)  # dedupe on resend
    station_id: str
    metric: str            # temperature | humidity | noise | light | uv | air | occupancy
    value: float | None
    unit: str              # e.g. C, %, ADC counts, people; use calibrated units only when supported
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    quality: Quality = Quality.OK


class CrossingEvent(BaseModel):
    station_id: str
    direction: str         # "in" | "out" | "incomplete"
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Assessment(BaseModel):
    place_id: str
    activity: str
    suitable: bool
    score: float | None
    reasons: list[str]
    measured_at: datetime | None
