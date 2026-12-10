"""Shared data model. Every module imports from here; nothing else defines records."""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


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
    id: str = Field(default_factory=lambda: uuid4().hex)
    station_id: str
    direction: Literal["in", "out"]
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


class IngestionBatch(BaseModel):
    events: list[CrossingEvent] = Field(default_factory=list)
    observations: list[Observation] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_records(self) -> IngestionBatch:
        station_ids = {event.station_id for event in self.events}
        station_ids.update(observation.station_id for observation in self.observations)
        if not station_ids:
            raise ValueError("an ingestion batch must contain at least one record")
        if any(not station_id.strip() for station_id in station_ids):
            raise ValueError("ingestion records must have a nonempty station_id")
        if len(station_ids) != 1:
            raise ValueError("all records in an ingestion batch must use one station_id")
        return self


class IngestResponse(BaseModel):
    accepted: int
    duplicates: int


class IngestionReceipt(BaseModel):
    accepted_events: int = Field(ge=0, strict=True)
    duplicate_events: int = Field(ge=0, strict=True)
    accepted_observations: int = Field(ge=0, strict=True)
    duplicate_observations: int = Field(ge=0, strict=True)


class Assessment(BaseModel):
    place_id: str
    activity: str
    suitable: bool
    score: float | None
    reasons: list[str]
    measured_at: datetime | None
