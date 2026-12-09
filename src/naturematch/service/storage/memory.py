"""In-process storage for local development and API tests."""

from threading import Lock

from naturematch.common.models import CrossingEvent, IngestionReceipt, Observation
from naturematch.service.storage.records import new_records, receipt, utc


class MemoryRecordStore:
    def __init__(self) -> None:
        self._observations: dict[str, Observation] = {}
        self._events: dict[str, CrossingEvent] = {}
        self._latest: dict[tuple[str, str], Observation] = {}
        self._lock = Lock()

    def check(self) -> None:
        """In-process storage is ready once the store has been created."""

    def save(
        self, events: list[CrossingEvent], observations: list[Observation]
    ) -> IngestionReceipt:
        with self._lock:
            new_events = new_records(events, self._events, "crossing event")
            new_obs = new_records(observations, self._observations, "observation")
            self._events.update((event.id, event) for event in new_events)
            for observation in new_obs:
                self._observations[observation.id] = observation
                key = (observation.station_id, observation.metric)
                current = self._latest.get(key)
                if current is None or utc(observation.ts) >= utc(current.ts):
                    self._latest[key] = observation
        return receipt(events, observations, new_events, new_obs)

    def get_latest(self, station_id: str) -> list[Observation]:
        with self._lock:
            return sorted(
                (record for (station, _), record in self._latest.items() if station == station_id),
                key=lambda record: record.metric,
            )

    def get_crossings(self, station_id: str) -> list[CrossingEvent]:
        with self._lock:
            return sorted(
                (event for event in self._events.values() if event.station_id == station_id),
                key=lambda event: utc(event.ts),
            )
