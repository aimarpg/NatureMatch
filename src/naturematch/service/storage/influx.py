"""Synchronous writes and durable readback for the API's InfluxDB 2.x backend."""

import logging
from collections import defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from threading import Event, Lock, Thread

from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.exceptions import InfluxDBError
from influxdb_client.client.write_api import SYNCHRONOUS
from urllib3.exceptions import HTTPError

from naturematch.common.models import (
    CheckinEvent,
    CrossingEvent,
    IngestionReceipt,
    IngestResponse,
    Observation,
)
from naturematch.service.checkin_summary import MATCH_WINDOW, match_taps
from naturematch.service.storage.records import (
    InvalidRecord,
    Record,
    StoreUnavailable,
    new_records,
    receipt,
    utc,
)

OBSERVATION = "nm_observation"
CROSSING = "nm_crossing"
CHECKIN = "nm_checkin"   # voluntary NFC check-ins; never part of occupancy
# Whole microseconds within InfluxDB's signed nanosecond timestamp range.
MIN_TIME = datetime(1677, 9, 21, 0, 12, 43, 145225, tzinfo=UTC)
MAX_TIME = datetime(2262, 4, 11, 23, 47, 16, 854775, tzinfo=UTC)
# Flux ranges exclude stop. Include the last representable Python microsecond.
RECORDS = """
from(bucket: bucketName)
  |> range(start: time(v: -9223372036854775000), stop: time(v: 9223372036854775001))
  |> filter(fn: (r) => r._measurement == measurement and r._field == "record")
"""
DATABASE_ERRORS = (InfluxDBError, HTTPError, OSError)
ID_QUERY_SIZE = 100
STATUS_REFRESH_SECONDS = 5
logger = logging.getLogger(__name__)


def record_key(record_id: str) -> str:
    return sha256(record_id.encode()).hexdigest()


def point_for(
    record: Observation | CrossingEvent | CheckinEvent, *, crossing_status: str | None = None,
) -> Point:
    timestamp = utc(record.ts)
    if not MIN_TIME <= timestamp <= MAX_TIME:
        raise InvalidRecord("Record timestamp is outside the InfluxDB range.")

    if isinstance(record, Observation):
        measurement = OBSERVATION
    elif isinstance(record, CheckinEvent):
        measurement = CHECKIN
    else:
        measurement = CROSSING
    # The complete record preserves nulls and supports exact ID-conflict checks. Typed
    # fields and tags make individual readings useful in Data Explorer and dashboards.
    point = (
        Point(measurement)
        .tag("record_key", record_key(record.id))
        .tag("station_id", record.station_id)
        .time(timestamp)
    )
    if isinstance(record, Observation):
        point.tag("metric", record.metric).tag("quality", record.quality).tag("unit", record.unit)
        if record.value is not None:
            if not isfinite(record.value):
                raise InvalidRecord("An observation value must be finite or null.")
            point.field("value", record.value)
    elif isinstance(record, CheckinEvent):
        point.tag("event", record.event).tag("activity", record.activity)
        point.tag("quality", record.quality).tag("matched", str(record.matched).lower())
        if crossing_status is not None:
            return point.field("crossing_status", crossing_status)
        point.field("count", 1)
    else:
        point.tag("direction", record.direction).field("count", 1)
    return point.field("record", record.model_dump_json())


class InfluxRecordStore:
    def __init__(self, *, url: str, org: str, bucket: str, token: str) -> None:
        self._bucket = bucket
        self._client = InfluxDBClient(url=url, org=org, token=token, timeout=3000)
        self._writer = self._client.write_api(write_options=SYNCHRONOUS)
        self._reader = self._client.query_api()
        # Serialize ID lookup and write within the central API's single worker.
        self._write_lock = Lock()
        self._status_dirty = Event()
        self._status_dirty.set()  # Recompute retained taps at startup, including late arrivals.
        self._status_stop = Event()
        self._status_worker: Thread | None = None
        self._crossing_statuses: dict[str, str] = {}
        self._next_status_deadline: datetime | None = None

    def start_checkin_status_updates(self) -> None:
        self._status_worker = Thread(target=self._update_checkin_statuses, name="checkin-status")
        self._status_worker.start()

    def close(self) -> None:
        if self._status_worker is not None:
            self._status_stop.set()
            self._status_worker.join()
        self._writer.close()
        self._client.close()

    def _update_checkin_statuses(self) -> None:
        while not self._status_stop.is_set():
            now = datetime.now(UTC)
            deadline = self._next_status_deadline
            if self._status_dirty.is_set() or (deadline is not None and now >= deadline):
                self._status_dirty.clear()
                try:
                    self._refresh_checkin_statuses(now)
                except StoreUnavailable:
                    self._status_dirty.set()
                    logger.warning("Could not update NFC crossing statuses. Will retry.")
            self._status_stop.wait(STATUS_REFRESH_SECONDS)

    def _refresh_checkin_statuses(self, now: datetime) -> None:
        checkins = self._read(CHECKIN, CheckinEvent, "", {})
        by_station = defaultdict(list)
        for checkin in checkins:
            by_station[checkin.station_id].append(checkin)

        statuses = {}
        points = []
        deadlines = []
        for station, taps in by_station.items():
            matches = match_taps(taps, self.get_crossings(station))
            for tap in taps:
                deadline = utc(tap.ts) + MATCH_WINDOW
                if tap.event == "expired":
                    status = "not_applicable"
                elif tap.id in matches:
                    status = "matched"
                elif now < deadline:
                    status = "pending"
                    deadlines.append(deadline)
                else:
                    status = "unmatched"
                statuses[tap.id] = status
                if self._crossing_statuses.get(tap.id) != status:
                    points.append(point_for(tap, crossing_status=status))
        if points:
            with self._write_lock:
                try:
                    self._writer.write(bucket=self._bucket, record=points)
                except DATABASE_ERRORS as exc:
                    raise StoreUnavailable from exc
        self._crossing_statuses = statuses
        self._next_status_deadline = min(deadlines, default=None)

    def check(self) -> None:
        try:
            self._reader.query(
                'from(bucket: bucketName) |> range(start: -1m) '
                '|> filter(fn: (r) => r._field == "record") |> limit(n: 1)',
                params={"bucketName": self._bucket},
            )
        except DATABASE_ERRORS as exc:
            raise StoreUnavailable from exc

    def save(
        self, events: list[CrossingEvent], observations: list[Observation]
    ) -> IngestionReceipt:
        with self._write_lock:
            new_events = new_records(
                events, self._existing(events, CROSSING, CrossingEvent), "crossing event"
            )
            new_obs = new_records(
                observations, self._existing(observations, OBSERVATION, Observation), "observation"
            )
            points = [point_for(record) for record in [*new_events, *new_obs]]
            try:
                if points:
                    self._writer.write(bucket=self._bucket, record=points)
            except DATABASE_ERRORS as exc:
                raise StoreUnavailable from exc
            finally:
                if events:
                    self._status_dirty.set()
        return receipt(events, observations, new_events, new_obs)

    def _existing(
        self, records: list[Record], measurement: str, model: type[Record]
    ) -> dict[str, Record]:
        keys = list(dict.fromkeys(record_key(record.id) for record in records))
        existing: dict[str, Record] = {}
        for offset in range(0, len(keys), ID_QUERY_SIZE):
            params = {f"key{i}": key for i, key in enumerate(keys[offset : offset + ID_QUERY_SIZE])}
            predicate = " or ".join(f"r.record_key == {key}" for key in params)
            matched = self._read(measurement, model, f" |> filter(fn: (r) => {predicate})", params)
            existing.update((record.id, record) for record in matched)
        return existing

    def _read(
        self, measurement: str, model: type[Record], pipeline: str, params: dict[str, str]
    ) -> list[Record]:
        try:
            tables = self._reader.query(
                RECORDS + pipeline,
                params={"bucketName": self._bucket, "measurement": measurement, **params},
            )
        except DATABASE_ERRORS as exc:
            raise StoreUnavailable from exc
        return [
            model.model_validate_json(row.get_value())
            for table in tables
            for row in table.records
        ]

    def get_latest(self, station_id: str) -> list[Observation]:
        observations = self._read(
            OBSERVATION,
            Observation,
            """
  |> filter(fn: (r) => r.station_id == station)
  |> group(columns: ["metric"])
  |> sort(columns: ["_time", "record_key"], desc: true)
  |> limit(n: 1)
""",
            {"station": station_id},
        )
        return sorted(observations, key=lambda record: record.metric)

    def get_crossings(self, station_id: str) -> list[CrossingEvent]:
        events = self._read(
            CROSSING,
            CrossingEvent,
            " |> filter(fn: (r) => r.station_id == station)",
            {"station": station_id},
        )
        return sorted(events, key=lambda event: (utc(event.ts), event.id))

    def save_checkins(self, checkins: list[CheckinEvent]) -> IngestResponse:
        with self._write_lock:
            new = new_records(
                checkins, self._existing(checkins, CHECKIN, CheckinEvent), "check-in"
            )
            points = [
                point_for(checkin).field(
                    "crossing_status", "not_applicable" if checkin.event == "expired" else "pending",
                )
                for checkin in new
            ]
            try:
                if points:
                    self._writer.write(bucket=self._bucket, record=points)
            except DATABASE_ERRORS as exc:
                raise StoreUnavailable from exc
            finally:
                if checkins:
                    self._status_dirty.set()
        return IngestResponse(accepted=len(new), duplicates=len(checkins) - len(new))

    def get_checkins(self, station_id: str) -> list[CheckinEvent]:
        checkins = self._read(
            CHECKIN,
            CheckinEvent,
            " |> filter(fn: (r) => r.station_id == station)",
            {"station": station_id},
        )
        return sorted(checkins, key=lambda checkin: (utc(checkin.ts), checkin.id))
