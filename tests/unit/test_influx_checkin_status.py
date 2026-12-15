"""Verify the InfluxDB field update with simulated taps and crossings."""

from datetime import UTC, datetime, timedelta

import pytest

from naturematch.common.models import CheckinEvent, CrossingEvent
from naturematch.service.storage.influx import InfluxRecordStore, point_for
from naturematch.service.storage.records import StoreUnavailable

TAP_TIME = datetime(2026, 12, 15, 18, 9, 13, tzinfo=UTC)


@pytest.fixture
def store(monkeypatch):
    storage = InfluxRecordStore(url="http://localhost:8086", org="test", bucket="test", token="test")
    taps = []
    crossings = []
    writes = []

    def read(measurement, model, pipeline, params):
        if model is CheckinEvent:
            return taps
        return [event for event in crossings if event.station_id == params["station"]]

    monkeypatch.setattr(storage, "_read", read)
    monkeypatch.setattr(
        storage._writer, "write", lambda *, bucket, record: writes.extend(record),
    )
    try:
        yield storage, taps, crossings, writes
    finally:
        storage.close()


def tap(event="out", station="NM-01"):
    return CheckinEvent(
        station_id=station, event=event, session="test-session", activity="quiet_studying",
        ts=TAP_TIME, matched=False,
    )


def test_status_is_written_on_existing_point_and_accepts_a_delayed_crossing(store):
    storage, taps, crossings, writes = store
    checkin = tap()
    assert storage.save_checkins([checkin]).accepted == 1
    original = writes.pop().to_line_protocol()
    assert 'crossing_status="pending"' in original
    assert "count=1i" in original
    taps.append(checkin)
    storage._refresh_checkin_statuses(TAP_TIME + timedelta(seconds=19))
    assert storage._next_status_deadline == TAP_TIME + timedelta(seconds=20)
    pending = point_for(checkin, crossing_status="pending")
    assert writes.pop().to_line_protocol() == pending.to_line_protocol()

    storage._refresh_checkin_statuses(TAP_TIME + timedelta(seconds=20))
    unmatched = writes.pop().to_line_protocol()
    assert 'crossing_status="unmatched"' in unmatched
    assert unmatched.split(" ")[0] == original.split(" ")[0]
    assert unmatched.rsplit(" ", 1)[1] == original.rsplit(" ", 1)[1]
    assert "record=" not in unmatched
    assert storage._next_status_deadline is None

    crossings.append(CrossingEvent(
        station_id=checkin.station_id, direction="out", ts=TAP_TIME + timedelta(seconds=19),
    ))
    storage._refresh_checkin_statuses(TAP_TIME + timedelta(minutes=5))
    assert 'crossing_status="matched"' in writes.pop().to_line_protocol()
    storage._refresh_checkin_statuses(TAP_TIME + timedelta(minutes=6))
    assert writes == []


def test_status_uses_one_crossing_per_tap_at_the_same_station_and_direction(store):
    storage, taps, crossings, writes = store
    taps.extend([tap(), tap(), tap(station="NM-02"), tap(event="in"), tap(event="expired")])
    crossings.append(CrossingEvent(
        station_id="NM-01", direction="out", ts=TAP_TIME + timedelta(seconds=1),
    ))
    storage._refresh_checkin_statuses(TAP_TIME + timedelta(seconds=30))
    lines = [point.to_line_protocol() for point in writes]
    assert sum('crossing_status="matched"' in line for line in lines) == 1
    assert sum('crossing_status="unmatched"' in line for line in lines) == 3
    assert sum('crossing_status="not_applicable"' in line for line in lines) == 1


def test_failed_status_write_can_be_retried(store, monkeypatch):
    storage, taps, _, writes = store
    taps.append(tap())

    def unavailable(**kwargs):
        raise OSError("test write failure")

    now = TAP_TIME + timedelta(seconds=30)
    with monkeypatch.context() as patch:
        patch.setattr(storage._writer, "write", unavailable)
        with pytest.raises(StoreUnavailable):
            storage._refresh_checkin_statuses(now)

    storage._refresh_checkin_statuses(now)
    assert 'crossing_status="unmatched"' in writes[0].to_line_protocol()
