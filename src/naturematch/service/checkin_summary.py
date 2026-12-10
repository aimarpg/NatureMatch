"""Aggregate counts of voluntary NFC check-ins at one station.

Never an occupancy estimate: only visitors who chose to tap their phone are counted, and the
numbers are kept apart from the entrance count. Only totals leave this module, never who.
"""
from collections import Counter
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from naturematch.common.models import CheckinEvent

SESSION_EXPIRY = timedelta(hours=4)       # same as the station and the app
NOTE = ("Voluntary NFC check-ins only. Not an occupancy estimate: visitors who do not tap "
        "their phone are not counted.")


class CheckinSummary(BaseModel):
    station_id: str
    generated_at: datetime
    window_hours: float
    checked_in_now: int        # visits with an entry and no exit or expiry yet
    visits: int                # entries in the window
    people: int                # distinct accounts among those entries
    unlinked_visits: int       # entries in the window not linked to any account
    people_total: int          # distinct accounts that ever checked in at this station
    by_activity: dict[str, int]
    note: str = NOTE


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def summarize(station_id: str, checkins: list[CheckinEvent], owners: dict[str, str],
              now: datetime, window: timedelta = timedelta(hours=24)) -> CheckinSummary:
    """owners maps a visit session to an account id, for linked visits only."""
    start = now - window
    entries = [c for c in checkins if c.event == "in"]
    recent = [c for c in entries if start <= _utc(c.ts) <= now]

    last: dict[str, CheckinEvent] = {}
    for c in sorted(checkins, key=lambda c: (_utc(c.ts), c.id)):
        last[c.session] = c
    inside = sum(1 for c in last.values()
                 if c.event == "in" and now - _utc(c.ts) < SESSION_EXPIRY)

    recent_sessions = {c.session for c in recent}
    return CheckinSummary(
        station_id=station_id,
        generated_at=now,
        window_hours=window.total_seconds() / 3600,
        checked_in_now=inside,
        visits=len(recent),
        people=len({owners[s] for s in recent_sessions if s in owners}),
        unlinked_visits=sum(1 for c in recent if c.session not in owners),
        people_total=len({owners[c.session] for c in entries if c.session in owners}),
        by_activity=dict(Counter(c.activity for c in recent)),
    )
