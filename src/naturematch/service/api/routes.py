"""HTTP endpoints for station ingestion, reads and service health."""

from collections.abc import Callable
from threading import Lock
from typing import Annotated, Protocol, TypeVar

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Request, status

from naturematch.common.models import (
    CrossingEvent,
    IngestionBatch,
    IngestionReceipt,
    IngestResponse,
    Observation,
)
from naturematch.service.storage.influx import InfluxStore
from naturematch.service.storage.memory import MemoryCrossingEventStore, MemoryObservationStore

router = APIRouter()
observation_store = MemoryObservationStore()
crossing_store = MemoryCrossingEventStore()
ingestion_lock = Lock()


def _configured_store(request: Request) -> InfluxStore | None:
    return getattr(request.app.state, "influx_store", None)


Database = Annotated[InfluxStore | None, Depends(_configured_store)]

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


def _new_records(records: list[Record], existing: dict[str, Record]) -> list[Record]:
    return list({record.id: record for record in records if record.id not in existing}.values())


def _ingest(
    observations: list[Observation], events: list[CrossingEvent], database: InfluxStore | None
) -> IngestionReceipt:
    # Keep conflict checks and writes together for the single API process.
    with ingestion_lock:
        if database is None:
            _validate_ids(events, crossing_store.get_by_id, "crossing event")
            _validate_ids(observations, observation_store.get_by_id, "observation")
            event_result = crossing_store.ingest(events)
            observation_result = observation_store.ingest(observations)
            accepted_events = event_result.accepted
            accepted_observations = observation_result.accepted
        else:
            prior_events = database.find_crossings([event.id for event in events])
            prior_observations = database.find_observations([row.id for row in observations])
            _validate_ids(events, prior_events.get, "crossing event")
            _validate_ids(observations, prior_observations.get, "observation")
            new_events = _new_records(events, prior_events)
            new_observations = _new_records(observations, prior_observations)
            database.write(new_observations, new_events)
            accepted_events = len(new_events)
            accepted_observations = len(new_observations)

    return IngestionReceipt(
        accepted_events=accepted_events,
        duplicate_events=len(events) - accepted_events,
        accepted_observations=accepted_observations,
        duplicate_observations=len(observations) - accepted_observations,
    )


@router.post(
    "/observations",
    tags=["Ingestion"],
    summary="Submit observations",
    status_code=status.HTTP_202_ACCEPTED,
    response_description="Counts of newly accepted and duplicate observations.",
    responses={409: ID_CONFLICT, 503: {"description": "InfluxDB storage is unavailable."}},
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
    database: Database,
) -> IngestResponse:
    """Send observations as a JSON array. Use the same ID and timestamp when retrying."""
    receipt = _ingest(observations, [], database)
    return IngestResponse(
        accepted=receipt.accepted_observations, duplicates=receipt.duplicate_observations
    )


@router.post(
    "/batches",
    tags=["Ingestion"],
    summary="Submit a station batch",
    status_code=status.HTTP_202_ACCEPTED,
    response_description="Accepted and duplicate counts for crossings and observations.",
    responses={409: ID_CONFLICT, 503: {"description": "InfluxDB storage is unavailable."}},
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
    database: Database,
) -> IngestionReceipt:
    """Send confirmed crossings and observations together. Both record types are optional
    individually, but the batch must contain at least one record and use one station ID.
    """
    return _ingest(batch.observations, batch.events, database)


@router.get(
    "/stations/{station_id}/latest",
    tags=["Stations"],
    summary="Get latest observations",
    response_description="One observation per reported metric, or an empty array.",
    responses={503: STORAGE_UNAVAILABLE},
)
def latest(station_id: StationID, database: Database) -> list[Observation]:
    """Return the newest received observation for each metric by observation timestamp.

    Use its timestamp and quality to judge freshness. Missing readings can have a null value.
    """
    store = database if database is not None else observation_store
    return store.get_latest(station_id)


@router.get(
    "/stations/{station_id}/crossings",
    tags=["Stations"],
    summary="List entrance crossings",
    response_description="Crossings in timestamp order, or an empty array.",
    responses={503: STORAGE_UNAVAILABLE},
)
def get_crossings(station_id: StationID, database: Database) -> list[CrossingEvent]:
    """Return the stored confirmed crossings for the station."""
    if database is not None:
        return database.get_crossings(station_id)
    return crossing_store.get_for_station(station_id)


@router.get(
    "/health",
    tags=["Service"],
    summary="Check API availability",
    response_description="The API is responding and configured storage is readable.",
    responses={503: {"description": "InfluxDB storage is unavailable."}},
)
def health(database: Database) -> dict[str, str]:
    """Check API readiness and access to the configured InfluxDB bucket."""
    if database is not None:
        database.check()
    return {"status": "ok"}
