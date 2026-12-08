import pytest
from fastapi.testclient import TestClient

from naturematch.common.models import CrossingEvent, IngestionBatch, Observation, Quality
from naturematch.service.api.app import app
from naturematch.service.api.routes import crossing_store, observation_store
from naturematch.station.spool import SQLiteOutbox

c = TestClient(app)


@pytest.fixture(autouse=True)
def clear_observation_store():
    observation_store.clear()
    crossing_store.clear()
    yield
    observation_store.clear()
    crossing_store.clear()


def test_health():
    assert c.get("/health").json() == {"status": "ok"}


def test_swagger_is_the_api_landing_page():
    response = c.get("/", follow_redirects=False)
    assert response.status_code == 200
    assert "SwaggerUIBundle" in response.text
    assert "/openapi.json" in response.text
    assert "/docs/theme.css" in response.text
    assert c.get("/docs/theme.css").headers["content-type"].startswith("text/css")


def test_openapi_documents_the_supported_routes():
    paths = c.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/health",
        "/observations",
        "/batches",
        "/stations/{station_id}/latest",
        "/stations/{station_id}/crossings",
    }

    for path in ("/observations", "/batches"):
        operation = paths[path]["post"]
        examples = operation["requestBody"]["content"]["application/json"]["examples"]
        assert examples
        for example in examples.values():
            assert c.post(path, json=example["value"]).status_code == 202
        assert {"202", "409", "422"} <= operation["responses"].keys()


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

    response = c.post("/observations", json=payload)

    assert response.status_code == 202
    assert response.json() == {"accepted": 2, "duplicates": 0}
    latest = c.get(f"/stations/{station_id}/latest")
    assert latest.status_code == 200
    rows = {item["metric"]: item for item in latest.json()}
    assert rows["temperature"]["value"] == 21.5
    assert rows["temperature"]["unit"] == "C"
    assert rows["light"]["value"] is None
    assert rows["light"]["quality"] == "missing"

    duplicate = c.post("/observations", json=payload)
    assert duplicate.status_code == 202
    assert duplicate.json() == {"accepted": 0, "duplicates": 2}

    older = dict(payload[0], id="temperature-older", value=18.0, ts="2026-12-03T09:00:00Z")
    accepted_older = c.post("/observations", json=[older])
    assert accepted_older.status_code == 202
    assert accepted_older.json() == {"accepted": 1, "duplicates": 0}
    latest_temperature = c.get(f"/stations/{station_id}/latest").json()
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

    assert c.post("/observations", json=[payload]).status_code == 202
    conflicting = dict(payload, value=200)
    response = c.post("/observations", json=[conflicting])

    assert response.status_code == 409


def test_ingestion_batch_stores_crossing_events_and_occupancy_separately():
    batch = {
        "events": [
            {
                "id": "crossing-1",
                "station_id": "counter-a",
                "direction": "in",
                "ts": "2026-12-05T10:00:00Z",
            }
        ],
        "observations": [
            {
                "id": "occupancy-1",
                "station_id": "counter-a",
                "metric": "occupancy",
                "value": 1,
                "unit": "people",
                "ts": "2026-12-05T10:00:00Z",
                "quality": "experimental",
            }
        ],
    }

    response = c.post("/batches", json=batch)

    assert response.status_code == 202
    assert response.json() == {
        "accepted_events": 1,
        "duplicate_events": 0,
        "accepted_observations": 1,
        "duplicate_observations": 0,
    }
    assert c.get("/stations/counter-a/crossings").json() == batch["events"]
    latest = c.get("/stations/counter-a/latest").json()
    assert latest == batch["observations"]

    duplicate = c.post("/batches", json=batch)
    assert duplicate.status_code == 202
    assert duplicate.json() == {
        "accepted_events": 0,
        "duplicate_events": 1,
        "accepted_observations": 0,
        "duplicate_observations": 1,
    }


def test_batch_conflict_does_not_partially_store_new_records():
    existing = {
        "events": [],
        "observations": [
            {
                "id": "fixed-observation",
                "station_id": "counter-b",
                "metric": "occupancy",
                "value": 2,
                "unit": "people",
                "ts": "2026-12-05T10:00:00Z",
                "quality": "experimental",
            }
        ],
    }
    assert c.post("/batches", json=existing).status_code == 202

    conflicting = {
        "events": [
            {
                "id": "must-not-be-stored",
                "station_id": "counter-b",
                "direction": "out",
                "ts": "2026-12-05T10:01:00Z",
            }
        ],
        "observations": [dict(existing["observations"][0], value=3)],
    }
    response = c.post("/batches", json=conflicting)

    assert response.status_code == 409
    assert c.get("/stations/counter-b/crossings").json() == []
    assert c.get("/stations/counter-b/latest").json()[0]["value"] == 2


def test_batch_requires_records_to_belong_to_one_station():
    response = c.post(
        "/batches",
        json={
            "events": [
                {
                    "station_id": "counter-a",
                    "direction": "in",
                    "ts": "2026-12-05T10:00:00Z",
                }
            ],
            "observations": [
                {
                    "station_id": "counter-b",
                    "metric": "occupancy",
                    "value": 1,
                    "unit": "people",
                    "quality": "experimental",
                }
            ],
        },
    )

    assert response.status_code == 422


def test_batch_rejects_empty_station_id():
    response = c.post(
        "/batches",
        json={
            "events": [],
            "observations": [
                {
                    "station_id": " ",
                    "metric": "occupancy",
                    "value": 0,
                    "unit": "people",
                    "quality": "experimental",
                }
            ],
        },
    )

    assert response.status_code == 422


def test_sqlite_outbox_delivers_crossing_and_occupancy_to_api(tmp_path):
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    outbox.enqueue(
        IngestionBatch(
            events=[
                CrossingEvent(
                    id="outbox-crossing",
                    station_id="outbox-station",
                    direction="out",
                )
            ],
            observations=[
                Observation(
                    id="outbox-occupancy",
                    station_id="outbox-station",
                    metric="occupancy",
                    value=4,
                    unit="people",
                    quality=Quality.EXPERIMENTAL,
                )
            ],
        )
    )

    assert outbox.flush("http://testserver", client=c) == 1
    assert c.get("/stations/outbox-station/crossings").json()[0]["direction"] == "out"
    latest = c.get("/stations/outbox-station/latest").json()
    assert latest[0]["metric"] == "occupancy"
    assert latest[0]["value"] == 4
    assert outbox.pending() == []


def test_crossing_event_id_conflict_is_rejected():
    initial = {
        "events": [
            {
                "id": "crossing-conflict",
                "station_id": "counter-c",
                "direction": "in",
                "ts": "2026-12-05T10:00:00Z",
            }
        ],
        "observations": [],
    }
    assert c.post("/batches", json=initial).status_code == 202

    conflicting = {
        "events": [dict(initial["events"][0], direction="out")],
        "observations": [],
    }
    response = c.post("/batches", json=conflicting)

    assert response.status_code == 409
    assert c.get("/stations/counter-c/crossings").json()[0]["direction"] == "in"
