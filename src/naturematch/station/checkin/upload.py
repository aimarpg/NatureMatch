"""Store-and-forward upload of check-in events to the API (POST /checkins).

Events are first written to the local JSONL spool (the station's own record), then queued
here in SQLite. `naturematch.station.spool.OutboxSender` sends the queue from a background
thread and retries while the API is unreachable, so taps at the reader never wait for the
network. Each event keeps its id, so a resend after a lost reply is counted by the API as a
duplicate instead of being stored twice.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

import httpx

from naturematch.common.models import CheckinEvent

log = logging.getLogger("naturematch.checkin")

CHECKINS_PATH = "/checkins"
MAX_PER_REQUEST = 100


def rejected(response: httpx.Response) -> bool:
    """A client error that a retry cannot fix (not 408 timeout or 429 rate limit)."""
    return 400 <= response.status_code < 500 and response.status_code not in (408, 429)


class CheckinOutbox:
    """Same interface as SQLiteOutbox (enqueue, pending, flush), for check-in events."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_checkins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    station_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=5.0)

    def enqueue(self, events: Iterable[CheckinEvent]) -> int:
        """Queue events; an event already waiting (same id) is not queued twice."""
        rows = [(e.id, e.station_id, e.model_dump_json()) for e in events]
        with closing(self._connect()) as connection, connection:
            before = connection.total_changes
            connection.executemany(
                "INSERT OR IGNORE INTO pending_checkins (event_id, station_id, payload) "
                "VALUES (?, ?, ?)",
                rows,
            )
            return connection.total_changes - before

    def pending(self) -> list[tuple[int, str]]:
        with closing(self._connect()) as connection:
            return connection.execute(
                "SELECT id, payload FROM pending_checkins ORDER BY id"
            ).fetchall()

    def _acknowledge(self, row_ids: list[int]) -> None:
        with closing(self._connect()) as connection, connection:
            connection.executemany(
                "DELETE FROM pending_checkins WHERE id = ?", [(i,) for i in row_ids]
            )

    def flush(self, api_url: str, *, client: httpx.Client | None = None) -> int:
        """Send everything queued, in order and per station. Returns the number of
        requests sent. Raises httpx.HTTPError on failure; unsent events stay queued."""
        if client is None:
            with httpx.Client(timeout=5.0) as session:
                return self.flush(api_url, client=session)
        endpoint = api_url.rstrip("/") + CHECKINS_PATH
        sent = 0
        pending = self.pending()
        while pending:
            station = CheckinEvent.model_validate_json(pending[0][1]).station_id
            chunk = []
            for row_id, payload in pending:
                event = CheckinEvent.model_validate_json(payload)
                if event.station_id != station or len(chunk) == MAX_PER_REQUEST:
                    break
                chunk.append((row_id, event))
            response = client.post(
                endpoint, json=[event.model_dump(mode="json") for _, event in chunk]
            )
            if rejected(response):
                # Retrying cannot help (invalid or conflicting ids). The events stay in the
                # JSONL spool; drop them from the queue so later check-ins still upload.
                log.error("API rejected %d check-in event(s) with HTTP %d, not retried "
                          "(still in the local spool): %s",
                          len(chunk), response.status_code, response.text[:200])
            else:
                response.raise_for_status()
            self._acknowledge([row_id for row_id, _ in chunk])
            sent += 1
            pending = pending[len(chunk):]
        return sent
