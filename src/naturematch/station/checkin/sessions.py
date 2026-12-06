"""Temporary check-in sessions at one station. Independent of the occupancy estimate."""
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from naturematch.common.models import CheckinEvent, Quality

from .protocol import PhoneMessage


@dataclass
class _Active:
    activity: str
    since: datetime


class SessionTracker:
    def __init__(self, station_id: str, expiry: timedelta = timedelta(hours=4),
                 quality: Quality = Quality.OK):
        self.station_id = station_id
        self.expiry = expiry
        self.quality = quality
        self._active: dict[str, _Active] = {}

    def _event(self, session: str, activity: str, event: str, ts: datetime,
               matched: bool = True) -> CheckinEvent:
        return CheckinEvent(station_id=self.station_id, session=session, activity=activity,
                            event=event, matched=matched, ts=ts, quality=self.quality)

    def handle(self, message: PhoneMessage, now: datetime) -> CheckinEvent | None:
        """Returns the event to record, or None for a repeated check-in."""
        active = self._active.get(message.session)
        if message.event == "in":
            if active is not None:
                return None
            self._active[message.session] = _Active(message.activity, now)
            return self._event(message.session, message.activity, "in", now)
        if active is None:
            # No known check-in here (expired, other station or station restart). Record it,
            # but never infer anything about occupancy from it.
            return self._event(message.session, message.activity, "out", now, matched=False)
        del self._active[message.session]
        return self._event(message.session, active.activity, "out", now)

    def expire(self, now: datetime) -> list[CheckinEvent]:
        expired = [s for s, a in self._active.items() if now - a.since >= self.expiry]
        events = []
        for session in expired:
            active = self._active.pop(session)
            events.append(self._event(session, active.activity, "expired", now))
        return events

    def restore(self, events: Iterable[CheckinEvent]) -> None:
        """Rebuild active sessions from recorded events (e.g. after a restart)."""
        for event in sorted(events, key=lambda e: e.ts):
            if event.station_id != self.station_id:
                continue
            if event.event == "in":
                self._active[event.session] = _Active(event.activity, event.ts)
            else:
                self._active.pop(event.session, None)

    def active_counts(self) -> dict[str, int]:
        """Active voluntary check-ins per activity. Not an occupancy estimate."""
        return dict(Counter(a.activity for a in self._active.values()))
