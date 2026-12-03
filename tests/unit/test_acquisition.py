"""Acquisition tests use fake sensor and HTTP transport boundaries."""
import unittest

import httpx

from naturematch.common.models import Observation, Quality
from naturematch.station.acquisition import acquire_and_post, collect_observations
from naturematch.station.sensors.base import Sensor


class FakeSensor(Sensor):
    name = "fake"

    def __init__(self, station_id: str, observations: list[Observation]) -> None:
        self.station_id = station_id
        self.observations = observations

    def read(self) -> list[Observation]:
        return self.observations


def observation(record_id: str, metric: str, value: float | None) -> Observation:
    return Observation(
        id=record_id,
        station_id="station-c",
        metric=metric,
        value=value,
        unit="ADC counts",
        quality=Quality.EXPERIMENTAL if value is not None else Quality.MISSING,
    )


class AcquisitionTests(unittest.TestCase):
    def test_collect_flattens_sensor_batches(self):
        sensors = [
            FakeSensor("station-c", [observation("one", "light", 120)]),
            FakeSensor("station-c", [observation("two", "noise", 240)]),
        ]

        collected = collect_observations(sensors)

        self.assertEqual([item.id for item in collected], ["one", "two"])

    def test_acquire_posts_json_observations_and_returns_receipt(self):
        received = {}

        def handle(request: httpx.Request) -> httpx.Response:
            received["url"] = str(request.url)
            received["body"] = request.read().decode()
            return httpx.Response(202, json={"accepted": 1, "duplicates": 0})

        client = httpx.Client(transport=httpx.MockTransport(handle))
        sensor = FakeSensor("station-c", [observation("record-1", "light", 123)])
        try:
            receipt = acquire_and_post([sensor], "http://station-api/", client=client)
        finally:
            client.close()

        self.assertEqual(received["url"], "http://station-api/api/v1/observations")
        self.assertIn('"station_id":"station-c"', received["body"])
        self.assertIn('"unit":"ADC counts"', received["body"])
        self.assertEqual((receipt.accepted, receipt.duplicates), (1, 0))

    def test_http_failure_is_not_reported_as_success(self):
        client = httpx.Client(
            transport=httpx.MockTransport(lambda _request: httpx.Response(503))
        )
        try:
            with self.assertRaises(httpx.HTTPStatusError):
                acquire_and_post([], "http://station-api", client=client)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
