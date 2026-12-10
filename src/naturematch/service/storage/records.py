"""Storage contract and retry semantics shared by the API backends."""

from datetime import UTC, datetime
from typing import Protocol, TypeVar

from naturematch.common.models import CrossingEvent, IngestionReceipt, Observation


class RecordConflict(Exception):
    """An ID was reused for a different record of the same kind."""


class InvalidRecord(Exception):
    """A record cannot be represented in storage."""


class StoreUnavailable(Exception):
    """The durable store could not complete the operation."""


class RecordStore(Protocol):
    def check(self) -> None: ...

    def save(
        self, events: list[CrossingEvent], observations: list[Observation]
    ) -> IngestionReceipt: ...

    def get_latest(self, station_id: str) -> list[Observation]: ...

    def get_crossings(self, station_id: str) -> list[CrossingEvent]: ...


Record = TypeVar("Record", Observation, CrossingEvent)


def new_records(records: list[Record], existing: dict[str, Record], kind: str) -> list[Record]:
    pending: dict[str, Record] = {}
    for record in records:
        if record.id in pending:
            if pending[record.id] != record:
                raise RecordConflict(f"{kind} id is reused with different content: {record.id}")
        elif record.id in existing:
            if existing[record.id] != record:
                raise RecordConflict(
                    f"{kind} id already exists with different content: {record.id}"
                )
        else:
            pending[record.id] = record
    return list(pending.values())


def receipt(
    events: list[CrossingEvent],
    observations: list[Observation],
    new_events: list[CrossingEvent],
    new_obs: list[Observation],
) -> IngestionReceipt:
    return IngestionReceipt(
        accepted_events=len(new_events),
        duplicate_events=len(events) - len(new_events),
        accepted_observations=len(new_obs),
        duplicate_observations=len(observations) - len(new_obs),
    )


def utc(timestamp: datetime) -> datetime:
    # Older callers may omit the UTC offset, while station-generated timestamps are aware.
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)
