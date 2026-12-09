"""Run against an isolated InfluxDB 2.x test bucket when configured."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from naturematch.service.api.app import app
from naturematch.service.api.routes import crossing_store, observation_store

pytestmark = pytest.mark.skipif(
    not os.getenv("NM_TEST_INFLUX_URL"), reason="requires an isolated InfluxDB 2.x test bucket"
)


@pytest.fixture
def influx_environment(monkeypatch):
    monkeypatch.setenv("NM_INFLUX_URL", os.environ["NM_TEST_INFLUX_URL"])
    monkeypatch.setenv("NM_INFLUX_TOKEN", os.environ["NM_TEST_INFLUX_TOKEN"])
    monkeypatch.setenv("NM_INFLUX_ORG", os.getenv("NM_TEST_INFLUX_ORG", "naturematch"))
    monkeypatch.setenv("NM_INFLUX_BUCKET", os.getenv("NM_TEST_INFLUX_BUCKET", "observations"))


def test_readings_and_crossings_survive_api_restart(influx_environment):
    station = uuid4().hex
    measured = datetime.now(UTC) - timedelta(minutes=1)
    temperature = {
        "id": f"{station}-temperature",
        "station_id": station,
        "metric": "temperature",
        "ts": measured.isoformat(),
        "value": 21.5,
        "unit": "C",
        "quality": "simulated",
    }
    missing = dict(
        temperature, id=f"{station}-light", metric="light", value=None,
        unit="ADC counts", quality="missing",
    )
    crossing = {
        "id": f"{station}-crossing",
        "station_id": station,
        "direction": "in",
        "ts": measured.isoformat(),
    }
    batch = {"observations": [temperature, missing], "events": [crossing]}
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        receipt = client.post("/batches", json=batch)
        assert receipt.status_code == 202, receipt.text
        assert receipt.json()["accepted_observations"] == 2

    observation_store.clear()
    crossing_store.clear()

    with TestClient(app) as client:
        duplicate = client.post("/batches", json=batch)
        assert duplicate.json() == {
            "accepted_events": 0,
            "duplicate_events": 1,
            "accepted_observations": 0,
            "duplicate_observations": 2,
        }
        conflicting = dict(temperature, station_id="other-station", value=99)
        assert client.post("/observations", json=[conflicting]).status_code == 409

        older = dict(
            temperature, id=f"{station}-older", value=18.0,
            ts=(measured - timedelta(hours=1)).isoformat(),
        )
        assert client.post("/observations", json=[older]).json()["accepted"] == 1
        latest = client.get(f"/stations/{station}/latest").json()
        rows = {row["metric"]: row for row in latest}
        assert rows["temperature"]["id"] == temperature["id"]
        assert rows["light"]["value"] is None
        assert rows["light"]["quality"] == "missing"
        assert client.get(f"/stations/{station}/crossings").json()[0]["id"] == crossing["id"]

        # InfluxDB points with the same station, metric and timestamp still have distinct IDs.
        same_time = dict(temperature, id=f"{station}-same-time", value=22)
        assert client.post("/observations", json=[same_time]).json()["accepted"] == 1
        assert client.post("/observations", json=[temperature, same_time]).json()["duplicates"] == 2


def test_database_auth_failure_returns_service_unavailable(influx_environment, monkeypatch):
    monkeypatch.setenv("NM_INFLUX_TOKEN", "invalid-test-token")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 503
        response = client.post("/observations", json=[{
            "station_id": "test-outage",
            "metric": "temperature",
            "value": 21.5,
            "unit": "C",
            "quality": "simulated",
        }])
        assert response.status_code == 503
        assert response.json() == {"detail": "InfluxDB storage is unavailable"}
