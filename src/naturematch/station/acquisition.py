"""Collect unified sensor observations and send them to the local JSON API."""
from __future__ import annotations

from collections.abc import Iterable

import httpx
from pydantic import BaseModel

from naturematch.common.models import IngestionBatch, IngestionReceipt, Observation
from naturematch.station.sensors.base import Sensor

OBSERVATIONS_PATH = "/api/v1/observations"
INGESTION_BATCH_PATH = "/api/v1/ingestion/batches"


class IngestResponse(BaseModel):
    accepted: int
    duplicates: int


def collect_observations(sensors: Iterable[Sensor]) -> list[Observation]:
    return [observation for sensor in sensors for observation in sensor.read()]


def post_observations(
    api_url: str,
    observations: Iterable[Observation],
    *,
    client: httpx.Client | None = None,
) -> IngestResponse:
    payload = [observation.model_dump(mode="json") for observation in observations]
    endpoint = f"{api_url.rstrip('/')}{OBSERVATIONS_PATH}"

    if client is not None:
        response = client.post(endpoint, json=payload)
        response.raise_for_status()
        return IngestResponse.model_validate(response.json())

    with httpx.Client(timeout=5.0) as session:
        response = session.post(endpoint, json=payload)
        response.raise_for_status()
        return IngestResponse.model_validate(response.json())


def post_ingestion_batch(
    api_url: str,
    batch: IngestionBatch,
    *,
    client: httpx.Client | None = None,
) -> IngestionReceipt:
    payload = batch.model_dump(mode="json")
    endpoint = f"{api_url.rstrip('/')}{INGESTION_BATCH_PATH}"

    if client is not None:
        response = client.post(endpoint, json=payload)
        response.raise_for_status()
        return IngestionReceipt.model_validate(response.json())

    with httpx.Client(timeout=5.0) as session:
        response = session.post(endpoint, json=payload)
        response.raise_for_status()
        return IngestionReceipt.model_validate(response.json())


def acquire_and_post(
    sensors: Iterable[Sensor],
    api_url: str,
    *,
    client: httpx.Client | None = None,
) -> IngestResponse:
    return post_observations(api_url, collect_observations(sensors), client=client)
