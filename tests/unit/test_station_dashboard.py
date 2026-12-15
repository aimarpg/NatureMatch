"""Exercise the dashboard with synthetic station logs."""

import json
from datetime import UTC, datetime

from naturematch.tools.station_dashboard import Dashboard, LogTail, main, render


def pair_record(ts="2026-12-15T17:37:24.773+00:00"):
    return json.dumps({
        "ts": ts,
        "station_id": "NM-test",
        "sensors": [
            {"distance": {"value": 94.34, "unit": "cm"}, "quality": "experimental"},
            {"distance": {"value": None, "unit": "cm"}, "quality": "invalid"},
        ],
    })


def test_snapshot_shows_counter_output_and_station_readings(tmp_path, capsys):
    (tmp_path / "console.log").write_text(
        "2026-12-15 18:37:21,124 INFO __main__ Starting station NM-test; "
        "local queues and NFC spool in data/full-station\n"
        "Calibrating from 10 consecutive valid pairs. Keep both zones clear.\n"
        "Calibration ready.\n"
        "ENTRY | 2026-12-15 18:37:22+01:00 | NM-test | estimated occupancy 1 [experimental]\n"
        "EXIT | 2026-12-15 18:37:24+01:00 | NM-test | estimated occupancy 0 [stale]\n"
        "2026-12-15 18:37:24,999 INFO __main__ "
        "2026-12-15T17:37:24+00:00: noise = 0.0 ADC counts [experimental]\n"
        "2026-12-15 18:37:26,000 INFO naturematch.checkin IN relaxing session dead... [ok]\n"
        "2026-12-15 18:37:27,000 INFO naturematch.checkin EXPIRED relaxing session dead... [ok]\n"
        "2026-12-15 18:37:27,000 WARNING station Upload delayed\n"
    )
    pair = pair_record(datetime.now(UTC).isoformat())
    (tmp_path / "ultrasonic-pairs.jsonl").write_text(pair + "\n")

    assert main(["--once", "--data-dir", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    for value in ("Station monitor", "Sensor A · Outside", "Sensor B · Inside", "94.3 cm",
                  "invalid", "0 people", "STALE", "17:37:22  ENTRY", "17:37:24  EXIT",
                  "Noise 0.0 ADC counts", "NFC Check-in · relaxing",
                  "Voluntary NFC  |  18:37:27 Pi time · NFC Expired · relaxing", "Upload delayed"):
        assert value in output
    assert "dead..." not in output
    assert "\x1b" not in output


def test_new_run_clears_previous_count_and_hides_previous_sonar():
    state = Dashboard()
    state.console_line("ENTRY | 2026-12-15 17:37:24+00:00 | NM-test | estimated occupancy 1 [ok]")
    state.pair_line(pair_record())
    state.console_line(
        "2026-12-15 18:37:30,000+01:00 INFO __main__ Starting station NM-test; "
        "local queues and NFC spool in data/full-station"
    )
    now = datetime.fromisoformat("2026-12-15T17:37:31Z")
    screen = render(state, now, 48, 20, color=False, sources=[])

    assert "Waiting for readings" in screen
    assert "Waiting for estimate" in screen
    assert "94.3 cm" not in screen
    assert "ENTRY" not in screen
    assert all(len(line) <= 48 for line in screen.splitlines())


def test_idle_sensor_and_old_count_are_labeled():
    state = Dashboard()
    state.console_line("EXIT | 2026-12-15 17:37:24+00:00 | NM-test | estimated occupancy 0 [ok]")
    state.pair_line(pair_record())
    now = datetime.fromisoformat("2026-12-15T17:39:24Z")
    screen = render(state, now, 80, 24, color=False, sources=[])

    assert "No new pair · 119s old" in screen
    assert "OK · old snapshot" in screen


def test_tail_completes_partial_line_and_handles_rotation_and_truncation(tmp_path):
    path = tmp_path / "console.log"
    tail = LogTail(path, limit=24)
    assert tail.read() == (False, [])
    assert tail.problem

    path.write_bytes(b"old line beyond the byte limit\ncomplete\npart")
    assert tail.read() == (True, ["complete"])
    with path.open("ab") as stream:
        stream.write(b"ial\nnew line\n")
    assert tail.read() == (False, ["partial", "new line"])
    assert tail.read() == (False, [])

    path.rename(tmp_path / "rotated.log")
    path.write_text("replacement log\n")
    assert tail.read() == (True, ["replacement log"])
    path.write_text("short\n")
    assert tail.read() == (True, ["short"])
