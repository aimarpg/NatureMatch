from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from naturematch.common.models import CrossingEvent, IngestionBatch, Observation, Quality
from naturematch.service.api.app import app
from naturematch.station.spool import SQLiteOutbox


@pytest.fixture
def c(monkeypatch):
    monkeypatch.delenv("NM_INFLUX_URL", raising=False)
    with TestClient(app) as client:
        yield client


def test_health(c):
    assert c.get("/health").json() == {"status": "ok"}


def test_swagger_is_the_api_landing_page(c):
    response = c.get("/", follow_redirects=False)
    assert response.status_code == 200
    assert "SwaggerUIBundle" in response.text
    assert "/openapi.json" in response.text
    assert "/docs/theme.css" in response.text
    assert c.get("/docs/theme.css").headers["content-type"].startswith("text/css")


def test_openapi_documents_the_supported_routes(c):
    paths = c.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/health",
        "/recommendations",
        "/observations",
        "/batches",
        "/stations/{station_id}/latest",
        "/stations/{station_id}/crossings",
        "/checkins",
        "/stations/{station_id}/checkins",
        "/stations/{station_id}/checkins/summary",
        "/auth/register",
        "/auth/login",
        "/auth/logout",
        "/auth/me",
        "/me/visits",
    }

    for path in ("/observations", "/batches", "/checkins"):
        operation = paths[path]["post"]
        examples = operation["requestBody"]["content"]["application/json"]["examples"]
        assert examples
        for example in examples.values():
            assert c.post(path, json=example["value"]).status_code == 202
        assert {"202", "409", "422"} <= operation["responses"].keys()


def test_ingest_observations_deduplicates_and_preserves_latest_timestamp(c):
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


def test_ingest_rejects_reuse_of_record_id_with_different_content(c):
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


def test_ingestion_batch_stores_crossing_events_and_occupancy_separately(c):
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


def test_batch_conflict_does_not_partially_store_new_records(c):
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


def test_batch_requires_records_to_belong_to_one_station(c):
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


def test_batch_rejects_empty_station_id(c):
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


def test_sqlite_outbox_delivers_crossing_and_occupancy_to_api(c, tmp_path):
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


def test_crossing_event_id_conflict_is_rejected(c):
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


def submit_conditions(client, station_id, *, people, noise, quality="simulated", age=0):
    values = {
        "occupancy": (people, "people"),
        "noise": (noise, "ADC counts"),
        "light": (800, "ADC counts"),
        "temperature": (22, "C"),
        "humidity": (52, "%"),
    }
    ts = datetime.now(UTC) - timedelta(seconds=age)
    observations = [
        Observation(station_id=station_id, metric=metric, value=value,
                    unit=unit, quality=quality, ts=ts).model_dump(mode="json")
        for metric, (value, unit) in values.items()
    ]
    assert client.post("/batches", json={"observations": observations}).status_code == 202


@pytest.mark.parametrize(("activity", "winner"), [
    ("quiet_studying", "demo-campus"),
    ("socialising", "demo-plaza"),
])
def test_recommendations_rank_both_demo_places_for_the_selected_activity(c, activity, winner):
    submit_conditions(c, "demo-campus", people=2, noise=100)
    submit_conditions(c, "demo-plaza", people=14, noise=850)

    response = c.get("/recommendations", params={"activity": activity, "demo": True})
    assert response.status_code == 200
    result = response.json()
    assert result["recommended_place_id"] == winner
    assert {place["place_id"] for place in result["assessments"]} == {"demo-campus", "demo-plaza"}
    first, second = result["assessments"]
    assert first["score"] > second["score"]
    assert first["accessibility"] == "unknown"
    assert first["factors"]["noise"]["observation"]["quality"] == "simulated"
    assert first["factors"]["noise"]["observation"]["unit"] == "ADC counts"


def test_recommendations_keep_simulated_inputs_out_of_live_results(c):
    submit_conditions(c, "demo-campus", people=2, noise=100)
    submit_conditions(c, "NM-01", people=2, noise=100)

    result = c.get("/recommendations?activity=quiet_studying").json()
    assert result["recommended_place_id"] is None
    only, = result["assessments"]
    assert only["station_id"] == "NM-01"
    assert only["status"] == "insufficient_data"
    assert only["factors"]["occupancy"]["status"] == "simulated"


def test_recommendations_can_recommend_one_monitored_place(c):
    submit_conditions(c, "NM-01", people=2, noise=100, quality="experimental")

    result = c.get("/recommendations?activity=quiet_studying").json()
    assert result["recommended_place_id"] == "NM-01"
    only, = result["assessments"]
    assert only["score"] == 100
    assert only["factors"]["occupancy"]["observation"]["quality"] == "experimental"


def test_recommendations_compare_real_campus_with_simulated_plaza(c):
    submit_conditions(c, "NM-01", people=2, noise=100, quality="experimental")
    submit_conditions(c, "NM-02", people=14, noise=850)
    submit_conditions(c, "demo-campus", people=2, noise=100)
    submit_conditions(c, "demo-plaza", people=14, noise=850)

    for activity, winner in (("quiet_studying", "NM-01"), ("socialising", "NM-02")):
        response = c.get("/recommendations", params={"activity": activity, "comparison": True})
        assert response.status_code == 200
        result = response.json()
        assert result["comparison"] is True
        assert result["recommended_place_id"] == winner
        places = {place["station_id"]: place for place in result["assessments"]}
        assert places.keys() == {"NM-01", "NM-02"}
        assert places["NM-01"]["simulated"] is False
        assert places["NM-02"]["simulated"] is True
        assert places["NM-01"]["factors"]["noise"]["observation"]["quality"] == "experimental"
        assert places["NM-02"]["factors"]["noise"]["observation"]["quality"] == "simulated"

    submit_conditions(c, "NM-01", people=2, noise=100, quality="simulated")
    result = c.get("/recommendations?activity=quiet_studying&comparison=true").json()
    campus = next(place for place in result["assessments"] if place["station_id"] == "NM-01")
    assert campus["score"] is None
    assert campus["factors"]["noise"]["status"] == "simulated"
    assert c.get("/recommendations?activity=quiet_studying&comparison=true&demo=true").status_code == 422


def test_recommendations_rank_old_simulated_readings_but_not_missing_places(c):
    submit_conditions(c, "demo-campus", people=2, noise=100, age=661)

    result = c.get("/recommendations?activity=quiet_studying&demo=true").json()
    assert result["recommended_place_id"] == "demo-campus"
    campus, plaza = result["assessments"]
    assert campus["score"] == 100
    assert all(factor["last_known"] for factor in campus["factors"].values())
    assert campus["factors"]["occupancy"]["observation"]["quality"] == "simulated"
    assert plaza["score"] is None
    assert plaza["factors"]["occupancy"]["status"] == "missing"


def test_recommendations_rank_places_even_when_every_score_is_low(c):
    submit_conditions(c, "NM-01", people=30, noise=2500, quality="experimental")
    submit_conditions(c, "NM-02", people=30, noise=900)

    result = c.get("/recommendations?activity=quiet_studying&comparison=true").json()
    assert result["recommended_place_id"] == "NM-02"
    assert [(a["place_id"], a["score"]) for a in result["assessments"]] == [
        ("NM-02", 35.29), ("NM-01", 30),
    ]


def test_recommendations_reject_unknown_activity(c):
    response = c.get("/recommendations?activity=unknown")
    assert response.status_code == 422
    assert "quiet_studying" in response.json()["detail"]


@pytest.mark.parametrize(("overrides", "status"), [
    ({"value": "NaN"}, "invalid"),
    ({"quality": "stale", "value": None}, "missing"),
    ({"unit": "percent"}, "unexpected_unit"),
    ({"ts": (datetime.now(UTC) + timedelta(days=1)).isoformat()}, "future"),
])
def test_recommendations_preserve_unusable_reading_status(c, overrides, status):
    submit_conditions(c, "NM-01", people=2, noise=100, quality="experimental", age=2)
    newer = {
        "station_id": "NM-01",
        "metric": "occupancy",
        "value": 2,
        "unit": "people",
        "ts": (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
        **overrides,
    }
    assert c.post("/observations", json=[newer]).status_code == 202

    response = c.get("/recommendations?activity=quiet_studying")
    assert response.status_code == 200
    result = response.json()
    assert result["recommended_place_id"] is None
    only, = result["assessments"]
    assert only["factors"]["occupancy"]["status"] == status
    if status == "invalid":
        assert only["factors"]["occupancy"]["observation"]["value"] is None
