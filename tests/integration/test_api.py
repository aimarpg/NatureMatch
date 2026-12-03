import pytest
from fastapi.testclient import TestClient

from naturematch.service.api.app import app
from naturematch.service.api.routes.observations import store

c = TestClient(app)


@pytest.fixture(autouse=True)
def clear_observation_store():
    store.clear()
    yield
    store.clear()


def test_health():
    assert c.get("/health").json() == {"status": "ok"}


def test_ingest_observations_deduplicates_and_preserves_latest_timestamp():
    station_id = "api-ingest-test"
    payload = [
        {
            "id": "temperature-new",
            "station_id": station_id,
            "metric": "temperature",
            "value": 21.5,
            "unit": "C",
            "ts": "2026-12-03T10:00:00Z",
            "quality": "experimental",
        },
        {
            "id": "light-missing",
            "station_id": station_id,
            "metric": "light",
            "value": None,
            "unit": "ADC counts",
            "ts": "2026-12-03T10:01:00Z",
            "quality": "missing",
        },
    ]

    response = c.post("/api/v1/observations", json=payload)

    assert response.status_code == 202
    assert response.json() == {"accepted": 2, "duplicates": 0}
    latest = c.get(f"/api/v1/stations/{station_id}/latest")
    assert latest.status_code == 200
    rows = {item["metric"]: item for item in latest.json()}
    assert rows["temperature"]["value"] == 21.5
    assert rows["temperature"]["unit"] == "C"
    assert rows["light"]["value"] is None
    assert rows["light"]["quality"] == "missing"

    duplicate = c.post("/api/v1/observations", json=payload)
    assert duplicate.status_code == 202
    assert duplicate.json() == {"accepted": 0, "duplicates": 2}

    older = dict(payload[0], id="temperature-older", value=18.0, ts="2026-12-03T09:00:00Z")
    accepted_older = c.post("/api/v1/observations", json=[older])
    assert accepted_older.status_code == 202
    assert accepted_older.json() == {"accepted": 1, "duplicates": 0}
    latest_temperature = c.get(f"/api/v1/stations/{station_id}/latest").json()
    latest_value = next(
        item["value"] for item in latest_temperature if item["metric"] == "temperature"
    )
    assert latest_value == 21.5


def test_ingest_rejects_reuse_of_record_id_with_different_content():
    payload = {
        "id": "conflicting-record",
        "station_id": "api-conflict-test",
        "metric": "noise",
        "value": 100,
        "unit": "ADC counts",
        "quality": "experimental",
    }

    assert c.post("/api/v1/observations", json=[payload]).status_code == 202
    conflicting = dict(payload, value=200)
    response = c.post("/api/v1/observations", json=[conflicting])

    assert response.status_code == 409
