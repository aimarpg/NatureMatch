"""HTTP endpoints for station ingestion, reads and service health."""

from collections.abc import Callable
from typing import Annotated, Protocol, TypeVar

from fastapi import APIRouter, Body, HTTPException, Path, status

from naturematch.common.models import (
    CrossingEvent,
    IngestionBatch,
    IngestionReceipt,
    IngestResponse,
    Observation,
)
from naturematch.service.storage.memory import MemoryCrossingEventStore, MemoryObservationStore

router = APIRouter()
observation_store = MemoryObservationStore()
crossing_store = MemoryCrossingEventStore()

StationID = Annotated[
    str, Path(description="Station identifier used in submitted records.", examples=["demo-01"])
]
SIMULATED_TEMPERATURE = {
    "id": "demo-temperature-001",
    "station_id": "demo-01",
    "metric": "temperature",
    "value": 21.5,
    "unit": "C",
    "ts": "2026-12-08T10:00:00Z",
    "quality": "simulated",
}
ID_CONFLICT = {
    "description": "A record ID was reused with different content. No records are accepted.",
    "content": {
        "application/json": {
            "example": {"detail": "observation id is reused with different content: demo-001"}
        }
    },
}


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


@router.post(
    "/observations",
    tags=["Ingestion"],
    summary="Submit observations",
    status_code=status.HTTP_202_ACCEPTED,
    response_description="Counts of newly accepted and duplicate observations.",
    responses={409: ID_CONFLICT},
)
def ingest_observations(
    observations: Annotated[
        list[Observation],
        Body(
            description=(
                "Sensor measurements or occupancy snapshots. For a missing reading, "
                "send a null value and set quality to missing."
            ),
            openapi_examples={
                "temperature": {
                    "summary": "Simulated temperature",
                    "value": [SIMULATED_TEMPERATURE],
                },
                "light": {
                    "summary": "Simulated raw light reading",
                    "value": [
                        {
                            **SIMULATED_TEMPERATURE,
                            "id": "demo-light-001",
                            "metric": "light",
                            "value": 410,
                            "unit": "ADC counts",
                        }
                    ],
                },
            },
        ),
    ],
) -> IngestResponse:
    """Send observations as a JSON array. Use the same ID and timestamp when retrying."""
    _validate_ids(observations, observation_store.get_by_id, "observation")
    result = observation_store.ingest(observations)
    return IngestResponse(accepted=result.accepted, duplicates=result.duplicates)


@router.post(
    "/batches",
    tags=["Ingestion"],
    summary="Submit a station batch",
    status_code=status.HTTP_202_ACCEPTED,
    response_description="Accepted and duplicate counts for crossings and observations.",
    responses={409: ID_CONFLICT},
)
def ingest_batch(
    batch: Annotated[
        IngestionBatch,
        Body(
            description="One or more records from a single station.",
            openapi_examples={
                "crossing": {
                    "summary": "Simulated entrance crossing with an occupancy snapshot",
                    "value": {
                        "events": [
                            {
                                "id": "demo-crossing-001",
                                "station_id": "demo-01",
                                "direction": "in",
                                "ts": "2026-12-08T10:00:00Z",
                            }
                        ],
                        "observations": [
                            {
                                **SIMULATED_TEMPERATURE,
                                "id": "demo-occupancy-001",
                                "metric": "occupancy",
                                "value": 1,
                                "unit": "people",
                            }
                        ],
                    },
                }
            },
        ),
    ],
) -> IngestionReceipt:
    """Send confirmed crossings and observations together. Both record types are optional
    individually, but the batch must contain at least one record and use one station ID.
    """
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


@router.get(
    "/stations/{station_id}/latest",
    tags=["Stations"],
    summary="Get latest observations",
    response_description="One observation per reported metric, or an empty array.",
)
def latest(station_id: StationID) -> list[Observation]:
    """Return the newest received observation for each metric by observation timestamp.

    Use its timestamp and quality to judge freshness. Missing readings can have a null value.
    """
    return observation_store.get_latest(station_id)


@router.get(
    "/stations/{station_id}/crossings",
    tags=["Stations"],
    summary="List entrance crossings",
    response_description="Crossings in timestamp order, or an empty array.",
)
def get_crossings(station_id: StationID) -> list[CrossingEvent]:
    """Return the confirmed crossings this process has received for the station."""
    return crossing_store.get_for_station(station_id)


@router.get(
    "/health",
    tags=["Service"],
    summary="Check API availability",
    response_description="Service process is responding.",
)
def health() -> dict[str, str]:
    """Check whether the HTTP process is running."""
    return {"status": "ok"}
