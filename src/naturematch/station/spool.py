"""SQLite-backed station outbox for store-and-forward API ingestion."""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import httpx
from pydantic import ValidationError

from naturematch.common.models import IngestionBatch
from naturematch.station.acquisition import post_ingestion_batch

logger = logging.getLogger(__name__)


class SQLiteOutbox:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5.0)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS pending_batches (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        payload TEXT NOT NULL
                    )
                    """
                )

    def enqueue(self, batch: IngestionBatch) -> None:
        payload = batch.model_dump_json()
        with closing(sqlite3.connect(self.path, timeout=5.0)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO pending_batches (payload) VALUES (?)",
                    (payload,),
                )

    def pending(self) -> list[tuple[int, str]]:
        with closing(sqlite3.connect(self.path, timeout=5.0)) as connection:
            return connection.execute(
                "SELECT id, payload FROM pending_batches ORDER BY id"
            ).fetchall()

    def acknowledge(self, batch_id: int) -> None:
        with closing(sqlite3.connect(self.path, timeout=5.0)) as connection:
            with connection:
                connection.execute("DELETE FROM pending_batches WHERE id = ?", (batch_id,))

    def flush(self, api_url: str, *, client: httpx.Client | None = None) -> int:
        pending = self.pending()
        if client is not None:
            return self._flush_pending(api_url, pending, client)
        with httpx.Client(timeout=5.0) as session:
            return self._flush_pending(api_url, pending, session)

    def _flush_pending(
        self,
        api_url: str,
        pending: list[tuple[int, str]],
        client: httpx.Client,
    ) -> int:
        sent = 0
        for batch_id, payload in pending:
            batch = IngestionBatch.model_validate_json(payload)
            post_ingestion_batch(api_url, batch, client=client)
            self.acknowledge(batch_id)
            sent += 1
        return sent


class OutboxSender:
    """Deliver queued batches off the sensor-reading thread and retry failures."""

    def __init__(
        self,
        outbox: SQLiteOutbox,
        api_url: str,
        *,
        retry_interval: float = 5.0,
    ) -> None:
        self.outbox = outbox
        self.api_url = api_url
        self.retry_interval = retry_interval
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="station-outbox", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._wake.set()

    def enqueue(self, batch: IngestionBatch) -> None:
        self.outbox.enqueue(batch)
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join()

    def _run(self) -> None:
        while True:
            self._wake.wait(self.retry_interval)
            self._wake.clear()
            # A stop requested during an earlier flush may follow an enqueue
            # which was too late for that flush's snapshot.
            stopping = self._stop.is_set()
            try:
                sent = self.outbox.flush(self.api_url)
                if sent:
                    logger.info("Delivered %d station batch(es)", sent)
            except (httpx.HTTPError, ValidationError, sqlite3.Error) as exc:
                logger.warning(
                    "Could not deliver station outbox; queued records will be retried: %s",
                    exc,
                )
            if stopping:
                return
