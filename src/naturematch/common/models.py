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
    EXPERIMENTAL = "experimental"   # gas / UV
    SIMULATED = "simulated"


class Observation(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)  # dedupe on resend
    station_id: str
    metric: str            # temperature | humidity | noise | light | uv | air | occupancy
    value: float | None
    unit: str              # C | % | dB | lx | idx | people
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    quality: Quality = Quality.OK


class CrossingEvent(BaseModel):
    station_id: str
    direction: str         # "in" | "out" | "incomplete"
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CheckinEvent(BaseModel):
    """Voluntary phone check-in/out at a station's RFID reader.

    Kept apart from occupancy: never added to or subtracted from the people count.
    """
    id: str = Field(default_factory=lambda: uuid4().hex)  # dedupe on resend
    station_id: str
    session: str           # random per visit, made by the phone app; not a device or card ID
    activity: str          # id from config/activity_profiles.yaml
    event: str             # "in" | "out" | "expired"
    matched: bool = True   # False: check-out with no known check-in at this station
    ts: datetime = Field(default_factory=lambda: datetime.now(UTC))
    quality: Quality = Quality.OK


class Assessment(BaseModel):
    place_id: str
    activity: str
    suitable: bool
    score: float | None
    reasons: list[str]
    measured_at: datetime | None
