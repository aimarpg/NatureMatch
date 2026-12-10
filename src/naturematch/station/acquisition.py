"""Collect unified sensor observations and send them to the local JSON API."""
from __future__ import annotations

from collections.abc import Iterable

import httpx
from pydantic import ValidationError

from naturematch.common.models import IngestionBatch, IngestionReceipt, IngestResponse, Observation
from naturematch.station.sensors.base import Sensor

OBSERVATIONS_PATH = "/observations"
INGESTION_BATCH_PATH = "/batches"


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
    if client is None:
        with httpx.Client(timeout=5.0) as session:
            return post_ingestion_batch(api_url, batch, client=session)

    endpoint = f"{api_url.rstrip('/')}{INGESTION_BATCH_PATH}"
    response = client.post(endpoint, json=batch.model_dump(mode="json"))
    response.raise_for_status()
    try:
        receipt = IngestionReceipt.model_validate_json(response.content)
    except ValidationError as exc:
        raise httpx.DecodingError("Invalid ingestion receipt", request=response.request) from exc

    events = receipt.accepted_events + receipt.duplicate_events
    observations = receipt.accepted_observations + receipt.duplicate_observations
    if events != len(batch.events) or observations != len(batch.observations):
        raise httpx.DecodingError(
            "Ingestion receipt does not account for every batch record", request=response.request
        )
    return receipt


def acquire_and_post(
    sensors: Iterable[Sensor],
    api_url: str,
    *,
    client: httpx.Client | None = None,
) -> IngestResponse:
    return post_observations(api_url, collect_observations(sensors), client=client)
