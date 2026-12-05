from collections.abc import Callable
from typing import Protocol, TypeVar

from fastapi import APIRouter, HTTPException, status

from naturematch.common.models import CrossingEvent, IngestionBatch, IngestionReceipt
from naturematch.service.storage.memory import MemoryCrossingEventStore

from .observations import store as observation_store

router = APIRouter(tags=["ingestion"])
crossing_store = MemoryCrossingEventStore()


class _RecordWithId(Protocol):
    id: str


Record = TypeVar("Record", bound=_RecordWithId)


def _validate_ids(
    records: list[Record],
    get_by_id: Callable[[str], Record | None],
    record_name: str,
) -> None:
    records_in_request: dict[str, Record] = {}
    for record in records:
        request_existing = records_in_request.get(record.id)
        if request_existing is not None and request_existing != record:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{record_name} id is reused with different content: {record.id}",
            )
        records_in_request[record.id] = record

        existing = get_by_id(record.id)
        if existing is not None and existing != record:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{record_name} id already exists with different content: {record.id}",
            )


@router.post("/ingestion/batches", status_code=status.HTTP_202_ACCEPTED)
def ingest_batch(batch: IngestionBatch) -> IngestionReceipt:
    _validate_ids(batch.events, crossing_store.get_by_id, "crossing event")
    _validate_ids(batch.observations, observation_store.get_by_id, "observation")

    events = crossing_store.ingest(batch.events)
    observations = observation_store.ingest(batch.observations)
    return IngestionReceipt(
        accepted_events=events.accepted,
        duplicate_events=events.duplicates,
        accepted_observations=observations.accepted,
        duplicate_observations=observations.duplicates,
    )


@router.get("/stations/{station_id}/crossings", response_model=list[CrossingEvent])
def get_crossings(station_id: str) -> list[CrossingEvent]:
    return crossing_store.get_for_station(station_id)
