"""Run the station entry point with simulated devices and an unavailable API."""

import fcntl
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from naturematch.service.api.app import app
from naturematch.station.checkin.upload import CheckinOutbox
from naturematch.station.spool import SQLiteOutbox

ROOT = Path(__file__).resolve().parents[2]


def test_simulated_station_queues_each_stream_while_offline(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_INFLUX_URL", raising=False)
    monkeypatch.delenv("NM_ACCOUNTS_DB", raising=False)
    state = tmp_path / "demo"
    result = subprocess.run(
        [
            sys.executable, "-m", "naturematch.station.full_station", "--simulate",
            "--api-url", "http://127.0.0.1:1", "--data-dir", str(state),
        ],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    output = result.stdout + result.stderr
    assert "LCD (simulated)" in output
    assert result.returncode == 1, output
    assert "Pending batches remain" in output

    station = "/stations/demo-full-station"
    with TestClient(app) as client:
        for name in ("environment-outbox", "station-outbox"):
            queue = SQLiteOutbox(state / f"{name}.sqlite3")
            assert queue.flush("http://testserver", client=client) > 0
            assert not queue.pending()
        checkins = CheckinOutbox(state / "checkin-outbox.sqlite3")
        assert checkins.flush("http://testserver", client=client) > 0
        assert not checkins.pending()

        latest = client.get(f"{station}/latest").json()
        assert {row["metric"] for row in latest} == {
            "temperature", "humidity", "noise", "light", "occupancy",
        }
        assert all(row["quality"] == "simulated" for row in latest)
        occupancy = next(row for row in latest if row["metric"] == "occupancy")
        assert occupancy["value"] == 0
        crossings = client.get(f"{station}/crossings").json()
        assert [row["direction"] for row in crossings] == ["in", "out"]
        taps = client.get(f"{station}/checkins").json()
        assert [row["event"] for row in taps] == ["in", "out"]
        assert all(row["quality"] == "simulated" for row in taps)


def test_full_station_requires_a_known_count_for_live_run(tmp_path):
    result = subprocess.run(
        [
            sys.executable, "-m", "naturematch.station.full_station",
            "--config", "config/station.example.yaml", "--data-dir", str(tmp_path),
        ],
        cwd=ROOT, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 2, result.stderr
    assert "--initial-count" in result.stderr
    assert not list(tmp_path.iterdir())


def test_full_station_refuses_to_share_an_active_state_directory(tmp_path):
    with (tmp_path / ".station.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [
                sys.executable, "-m", "naturematch.station.full_station", "--simulate",
                "--api-url", "http://127.0.0.1:1", "--data-dir", str(tmp_path),
            ],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode == 1
    assert "already using" in result.stdout
    assert not list(tmp_path.glob("*.sqlite3"))
