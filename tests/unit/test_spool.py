import json

import httpx
import pytest

from naturematch.common.models import CrossingEvent, IngestionBatch, Observation, Quality
from naturematch.station.spool import SQLiteOutbox


def make_batch():
    return IngestionBatch(
        events=[CrossingEvent(id="event-1", station_id="station-a", direction="in")],
        observations=[
            Observation(
                id="observation-1",
                station_id="station-a",
                metric="occupancy",
                value=1,
                unit="people",
                quality=Quality.EXPERIMENTAL,
            )
        ],
    )


def test_outbox_posts_batch_and_removes_it_after_success(tmp_path):
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    batch = make_batch()
    outbox.enqueue(batch)
    received = {}

    def handle(request):
        received["url"] = str(request.url)
        received["payload"] = request.read()
        return httpx.Response(
            202,
            json={
                "accepted_events": 1,
                "duplicate_events": 0,
                "accepted_observations": 1,
                "duplicate_observations": 0,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert outbox.flush("http://station-api/", client=client) == 1

    assert received["url"] == "http://station-api/batches"
    payload = json.loads(received["payload"])
    assert payload["events"][0]["id"] == "event-1"
    assert payload["observations"][0]["id"] == "observation-1"
    assert outbox.pending() == []


def test_outbox_keeps_same_batch_for_retry_after_http_failure(tmp_path):
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    batch = make_batch()
    outbox.enqueue(batch)
    payload_before = outbox.pending()[0][1]

    with httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(503))
    ) as client, pytest.raises(httpx.HTTPStatusError):
        outbox.flush("http://station-api", client=client)

    assert outbox.pending()[0][1] == payload_before

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                202,
                json={
                    "accepted_events": 1,
                    "duplicate_events": 0,
                    "accepted_observations": 1,
                    "duplicate_observations": 0,
                },
            )
        )
    ) as client:
        assert outbox.flush("http://station-api", client=client) == 1

    assert outbox.pending() == []


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(202, text="not a JSON receipt"),
        httpx.Response(
            202,
            json={
                "accepted_events": 1,
                "duplicate_events": 0,
                "accepted_observations": 0,
                "duplicate_observations": 0,
            },
        ),
    ],
)
def test_outbox_keeps_batch_without_complete_receipt(tmp_path, response):
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    outbox.enqueue(make_batch())
    original = outbox.pending()

    with httpx.Client(
        transport=httpx.MockTransport(lambda _request: response)
    ) as client, pytest.raises(httpx.HTTPError):
        outbox.flush("http://station-api", client=client)

    assert outbox.pending() == original


def test_outbox_accepts_a_receipt_for_an_identical_resend(tmp_path):
    outbox = SQLiteOutbox(tmp_path / "outbox.sqlite3")
    outbox.enqueue(make_batch())

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                202,
                json={
                    "accepted_events": 0,
                    "duplicate_events": 1,
                    "accepted_observations": 0,
                    "duplicate_observations": 1,
                },
            )
        )
    ) as client:
        assert outbox.flush("http://station-api", client=client) == 1

    assert outbox.pending() == []
