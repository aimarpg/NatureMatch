"""Live tests. Use an isolated InfluxDB instance and its dedicated test bucket."""

import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from naturematch.common.models import IngestionBatch
from naturematch.service.api.app import app
from naturematch.station.spool import SQLiteOutbox


@pytest.fixture
def influx_backend(monkeypatch):
    settings = ("URL", "ORG", "BUCKET", "TOKEN")
    if not all(os.getenv(f"NM_TEST_INFLUX_{key}") for key in settings):
        pytest.skip("Set NM_TEST_INFLUX_* to use an isolated InfluxDB test instance")
    for key in settings:
        monkeypatch.setenv(f"NM_INFLUX_{key}", os.environ[f"NM_TEST_INFLUX_{key}"])


@pytest.fixture
def batch():
    station = f"simulated-{uuid4().hex}"
    ts = "2026-01-02T03:04:05Z"
    return {
        "events": [
            {"id": f"{station}-{i}", "station_id": station, "ts": ts, "direction": "in"}
            for i in range(2)
        ],
        "observations": [
            {
                "id": f"{station}-temperature",
                "station_id": station,
                "ts": ts,
                "metric": "temperature",
                "value": 21.5,
                "unit": "C",
                "quality": "simulated",
            },
            {
                "id": f"{station}-light",
                "station_id": station,
                "ts": ts,
                "metric": "light",
                "value": None,
                "unit": "ADC counts",
                "quality": "missing",
            },
        ],
    }


def test_influx_reads_and_deduplication_survive_api_restart(influx_backend, batch):
    with TestClient(app) as client:
        assert client.post("/batches", json=batch).json() == {
            "accepted_events": 2,
            "duplicate_events": 0,
            "accepted_observations": 2,
            "duplicate_observations": 0,
        }

    station = batch["events"][0]["station_id"]
    with TestClient(app) as client:
        response = client.get(f"/stations/{station}/crossings")
        assert response.status_code == 200
        assert sorted(response.json(), key=lambda event: event["id"]) == batch["events"]
        response = client.get(f"/stations/{station}/latest")
        assert sorted(response.json(), key=lambda obs: obs["metric"]) == sorted(
            batch["observations"], key=lambda obs: obs["metric"]
        )
        assert client.post("/batches", json=batch).json() == {
            "accepted_events": 0,
            "duplicate_events": 2,
            "accepted_observations": 0,
            "duplicate_observations": 2,
        }
        assert client.post("/observations", json=batch["observations"]).json() == {
            "accepted": 0,
            "duplicates": 2,
        }
        changed = dict(batch["observations"][0], value=42, ts="2025-01-01T10:00:00Z")
        new_event = dict(batch["events"][0], id=f"{station}-conflict-test")
        response = client.post("/batches", json={"events": [new_event], "observations": [changed]})
        assert response.status_code == 409
        assert len(client.get(f"/stations/{station}/crossings").json()) == 2
        newer = dict(
            batch["observations"][0], id=f"{station}-newer", ts="2026-01-03T03:04:05Z"
        )
        assert client.post("/observations", json=[newer]).json() == {
            "accepted": 1,
            "duplicates": 0,
        }
        latest = client.get(f"/stations/{station}/latest").json()
        assert next(row for row in latest if row["metric"] == "temperature") == newer


def test_influx_failure_keeps_station_batch_queued(monkeypatch, tmp_path, batch):
    monkeypatch.setenv("NM_INFLUX_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("NM_INFLUX_ORG", "naturematch-tests")
    monkeypatch.setenv("NM_INFLUX_BUCKET", "naturematch-tests")
    monkeypatch.setenv("NM_INFLUX_TOKEN", "test-token")
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    outbox.enqueue(IngestionBatch.model_validate(batch))
    with TestClient(app) as client:
        with pytest.raises(httpx.HTTPStatusError) as error:
            outbox.flush("http://testserver", client=client)
        assert error.value.response.status_code == 503
        assert len(outbox.pending()) == 1
        assert client.get("/health").json() == {"status": "ok"}


def test_influx_retry_completes_partial_write(influx_backend, monkeypatch, tmp_path, batch):
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    outbox.enqueue(IngestionBatch.model_validate(batch))
    with TestClient(app) as client:
        writer = app.state.storage._writer
        write = writer.write

        def partial_write(*, bucket, record):
            write(bucket=bucket, record=record[:1])
            raise OSError("simulated failure after the first point reached InfluxDB")

        with monkeypatch.context() as patch:
            patch.setattr(writer, "write", partial_write)
            with pytest.raises(httpx.HTTPStatusError) as error:
                outbox.flush("http://testserver", client=client)
            assert error.value.response.status_code == 503
            assert len(outbox.pending()) == 1

        assert outbox.flush("http://testserver", client=client) == 1
        assert outbox.pending() == []
        station = batch["events"][0]["station_id"]
        assert len(client.get(f"/stations/{station}/crossings").json()) == 2
        assert len(client.get(f"/stations/{station}/latest").json()) == 2
