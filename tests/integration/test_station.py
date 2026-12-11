import httpx

from naturematch.common.models import IngestionBatch, Quality
from naturematch.station.main import main
from naturematch.station.spool import SQLiteOutbox


def test_station_uses_env_file_and_retries_the_original_observations(tmp_path, monkeypatch):
    monkeypatch.delenv("API_URL", raising=False)
    config = tmp_path / "station.yaml"
    config.write_text("station_id: demo-pi\napi_url: http://fallback\n")
    env_file = tmp_path / "station.env"
    env_file.write_text("API_URL=http://station-api:8000\n")
    db = tmp_path / "environment.sqlite3"
    args = [
        "--config", str(config), "--env-file", str(env_file),
        "--outbox", str(db), "--simulate", "--once",
    ]

    def offline(api_url, batch, *, client):
        raise httpx.ConnectError("simulated network outage")

    monkeypatch.setattr("naturematch.station.spool.post_ingestion_batch", offline)
    assert main(args) == 1
    outbox = SQLiteOutbox(db)
    [(_, payload)] = outbox.pending()
    original = IngestionBatch.model_validate_json(payload)
    assert not original.events
    assert {reading.metric for reading in original.observations} == {
        "temperature", "humidity", "light", "noise",
    }
    assert all(
        reading.station_id == "demo-pi" and reading.quality == Quality.SIMULATED
        for reading in original.observations
    )

    received = []

    def online(api_url, batch, *, client):
        assert api_url == "http://station-api:8000"
        received.append(batch)

    monkeypatch.setattr("naturematch.station.spool.post_ingestion_batch", online)
    assert main(args) == 0
    assert received[0] == original
    assert len(received) == 2
    assert outbox.pending() == []
