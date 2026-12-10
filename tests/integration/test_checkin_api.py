"""Check-in events through the API and the station's upload queue. In-memory storage and
simulated events only: no reader, phone or InfluxDB involved."""
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from naturematch.common.models import CheckinEvent, Quality
from naturematch.service.api.app import app
from naturematch.service.storage.influx import CHECKIN, point_for
from naturematch.station.checkin.upload import CheckinOutbox
from naturematch.station.spool import OutboxSender

T0 = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)


@pytest.fixture
def c(monkeypatch):
    monkeypatch.delenv("NM_INFLUX_URL", raising=False)
    with TestClient(app) as client:
        yield client


def checkin(i: int, event: str = "in", station: str = "NM-test", **extra) -> CheckinEvent:
    return CheckinEvent(id=f"{station}-{i}", station_id=station, session="00112233445566aa",
                        activity="relaxing", event=event, ts=T0 + timedelta(minutes=i),
                        quality=Quality.SIMULATED, **extra)


def body(*events: CheckinEvent) -> list[dict]:
    return [e.model_dump(mode="json") for e in events]


def test_checkins_are_stored_listed_and_deduplicated(c):
    entry, leave = checkin(1), checkin(2, "out")
    r = c.post("/checkins", json=body(leave, entry))
    assert r.status_code == 202 and r.json() == {"accepted": 2, "duplicates": 0}
    assert c.post("/checkins", json=body(entry)).json() == {"accepted": 0, "duplicates": 1}
    listed = c.get("/stations/NM-test/checkins").json()
    assert [e["event"] for e in listed] == ["in", "out"]          # timestamp order
    assert c.get("/stations/other/checkins").json() == []


def test_checkins_never_become_crossings_or_occupancy(c):
    c.post("/checkins", json=body(checkin(1), checkin(2, "out")))
    assert c.get("/stations/NM-test/crossings").json() == []
    assert c.get("/stations/NM-test/latest").json() == []


@pytest.mark.parametrize("payload", [
    [],
    body(checkin(1), checkin(2, station="NM-other")),
    body(checkin(1, station=" ")),
    [{**body(checkin(1))[0], "event": "arrived"}],
])
def test_invalid_checkin_batches_are_rejected(c, payload):
    assert c.post("/checkins", json=payload).status_code == 422


def test_reused_checkin_id_with_other_content_is_a_conflict(c):
    c.post("/checkins", json=body(checkin(1)))
    assert c.post("/checkins", json=body(checkin(1, "out"))).status_code == 409


def test_influx_point_keeps_checkins_in_their_own_measurement():
    point = point_for(checkin(1, matched=False)).to_line_protocol()
    assert point.startswith(CHECKIN + ",")
    assert "event=in" in point and "matched=false" in point and "count=1i" in point
    assert "direction" not in point


# ---------- station upload queue ----------

def test_outbox_uploads_to_the_api_and_survives_resends(c, tmp_path):
    outbox = CheckinOutbox(tmp_path / "out.sqlite3")
    assert outbox.enqueue([checkin(1), checkin(2, "out")]) == 2
    assert outbox.enqueue([checkin(1)]) == 0                    # already waiting
    assert outbox.flush("http://testserver", client=c) == 1
    assert outbox.pending() == []
    outbox.enqueue([checkin(1), checkin(3, "in")])              # resend after a lost reply
    outbox.flush("http://testserver", client=c)
    assert len(c.get("/stations/NM-test/checkins").json()) == 3


def test_outbox_keeps_events_while_the_api_is_down(tmp_path):
    def down(request):
        raise httpx.ConnectError("no route to host", request=request)

    outbox = CheckinOutbox(tmp_path / "out.sqlite3")
    outbox.enqueue([checkin(1)])
    with httpx.Client(transport=httpx.MockTransport(down)) as client:
        with pytest.raises(httpx.ConnectError):
            outbox.flush("http://api", client=client)
    assert len(outbox.pending()) == 1
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as client:
        with pytest.raises(httpx.HTTPStatusError):
            outbox.flush("http://api", client=client)
    assert len(outbox.pending()) == 1


def test_outbox_drops_permanently_rejected_events_but_keeps_going(tmp_path):
    seen = []

    def api(request):
        seen.append(request.content)
        return httpx.Response(422 if len(seen) == 1 else 202, json={})

    outbox = CheckinOutbox(tmp_path / "out.sqlite3")
    outbox.enqueue([checkin(1, station="A"), checkin(2, station="B")])  # one request each
    with httpx.Client(transport=httpx.MockTransport(api)) as client:
        assert outbox.flush("http://api", client=client) == 2
    assert outbox.pending() == [] and len(seen) == 2


def test_station_queues_every_recorded_event(tmp_path):
    from naturematch.station.checkin.__main__ import Station
    from naturematch.station.checkin.protocol import PhoneMessage
    from naturematch.station.checkin.sessions import SessionTracker

    queued = []

    class Uploader:
        def enqueue(self, events):
            queued.extend(events)

    station = Station(SessionTracker("NM-01"), tmp_path / "c.jsonl", uploader=Uploader())
    station.record(PhoneMessage("in", "relaxing", "aa" * 8))
    station.record(PhoneMessage("in", "relaxing", "aa" * 8))    # repeated: nothing new
    station.record(PhoneMessage("out", "relaxing", "aa" * 8))
    assert [e.event for e in queued] == ["in", "out"]
    assert (tmp_path / "c.jsonl").read_text().count("\n") == 2


def test_sender_thread_delivers_queued_checkins(c, tmp_path):
    outbox = CheckinOutbox(tmp_path / "out.sqlite3")
    sender = OutboxSender(outbox, "http://testserver", retry_interval=0.05)
    outbox.flush = lambda url, _flush=outbox.flush: _flush(url, client=c)
    sender.start()
    sender.enqueue([checkin(1)])
    sender.stop()
    assert outbox.pending() == []
    assert len(c.get("/stations/NM-test/checkins").json()) == 1
