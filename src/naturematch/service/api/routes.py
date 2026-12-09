"""HTTP endpoints for station ingestion, reads and service health."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Request, status

from naturematch.common.models import (
    CrossingEvent,
    IngestionBatch,
    IngestionReceipt,
    IngestResponse,
    Observation,
)
from naturematch.service.storage.records import RecordStore

router = APIRouter()


def get_storage(request: Request) -> RecordStore:
    return request.app.state.storage


Storage = Annotated[RecordStore, Depends(get_storage)]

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


STORAGE_UNAVAILABLE = {
    "description": "Storage is temporarily unavailable. Retry with the same IDs.",
}


@router.post(
    "/observations",
    tags=["Ingestion"],
    summary="Submit observations",
    status_code=status.HTTP_202_ACCEPTED,
    response_description="Counts of newly accepted and duplicate observations.",
    responses={409: ID_CONFLICT, 503: STORAGE_UNAVAILABLE},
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
    storage: Storage,
) -> IngestResponse:
    """Send observations as a JSON array. Use the same ID and timestamp when retrying."""
    result = storage.save([], observations)
    return IngestResponse(
        accepted=result.accepted_observations, duplicates=result.duplicate_observations
    )


@router.post(
    "/batches",
    tags=["Ingestion"],
    summary="Submit a station batch",
    status_code=status.HTTP_202_ACCEPTED,
    response_description="Accepted and duplicate counts for crossings and observations.",
    responses={409: ID_CONFLICT, 503: STORAGE_UNAVAILABLE},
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
    storage: Storage,
) -> IngestionReceipt:
    """Send confirmed crossings and observations together. Both record types are optional
    individually, but the batch must contain at least one record and use one station ID.
    """
    return storage.save(batch.events, batch.observations)


@router.get(
    "/stations/{station_id}/latest",
    tags=["Stations"],
    summary="Get latest observations",
    response_description="One observation per reported metric, or an empty array.",
    responses={503: STORAGE_UNAVAILABLE},
)
def latest(station_id: StationID, storage: Storage) -> list[Observation]:
    """Return the newest received observation for each metric by observation timestamp.

    Use its timestamp and quality to judge freshness. Missing readings can have a null value.
    """
    return storage.get_latest(station_id)


@router.get(
    "/stations/{station_id}/crossings",
    tags=["Stations"],
    summary="List entrance crossings",
    response_description="Crossings in timestamp order, or an empty array.",
    responses={503: STORAGE_UNAVAILABLE},
)
def get_crossings(station_id: StationID, storage: Storage) -> list[CrossingEvent]:
    """Return the station's stored confirmed crossings."""
    return storage.get_crossings(station_id)


@router.get(
    "/health",
    tags=["Service"],
    summary="Check API availability",
    response_description="The API is responding and configured storage is readable.",
    responses={503: STORAGE_UNAVAILABLE},
)
def health(storage: Storage) -> dict[str, str]:
    """Check API readiness and access to the configured storage."""
    storage.check()
    return {"status": "ok"}
