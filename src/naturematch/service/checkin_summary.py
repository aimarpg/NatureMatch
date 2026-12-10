"""Aggregate counts of voluntary NFC check-ins at one station.

Never an occupancy estimate: only visitors who chose to tap their phone are counted, and the
occupancy estimate is never changed by them. Only totals leave this module, never who.

Since 10 December 2026 (team decision pending, docs/checkin.md) a tap is matched with the
entrance crossing that follows it: the first crossing in the same direction within
MATCH_WINDOW, each crossing used once. That tells how many of the people the entrance counter
saw inside registered an activity, and which. A tap without such a crossing stays unmatched and
is not counted as inside; an anonymous crossing is never used to end a session.
"""
from bisect import bisect_left
from collections import Counter
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from naturematch.common.models import CheckinEvent, CrossingEvent

SESSION_EXPIRY = timedelta(hours=4)       # same as the station and the app
MATCH_WINDOW = timedelta(seconds=20)      # tap, then cross the entrance sensor
NOTE = ("Voluntary NFC check-ins only. Not an occupancy estimate: visitors who do not tap "
        "their phone are not counted. with_activity_inside counts check-ins whose tap was "
        "followed by an entrance crossing within match_window_s; it is part of, not added "
        "to, the occupancy estimate.")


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
    with_activity_inside: int = 0          # checked in now AND the entry tap matched a crossing
    with_activity_by_activity: dict[str, int] = {}
    taps_matched: int = 0                  # entry/exit taps in the window matched to a crossing
    taps_unmatched: int = 0                # entry/exit taps in the window with no crossing
    match_window_s: float = MATCH_WINDOW.total_seconds()
    note: str = NOTE


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def match_taps(checkins: list[CheckinEvent], crossings: list[CrossingEvent],
               window: timedelta = MATCH_WINDOW) -> dict[str, str]:
    """Pair each entry/exit tap with the first unused crossing in the same direction that
    happens 0..window after it. Returns check-in id -> crossing id, matched taps only."""
    lanes = {
        direction: sorted((c for c in crossings if c.direction == direction),
                          key=lambda c: (_utc(c.ts), c.id))
        for direction in ("in", "out")
    }
    times = {d: [_utc(c.ts) for c in lane] for d, lane in lanes.items()}
    used: set[str] = set()
    matches: dict[str, str] = {}
    taps = sorted((c for c in checkins if c.event in ("in", "out")),
                  key=lambda c: (_utc(c.ts), c.id))
    for tap in taps:
        start = _utc(tap.ts)
        lane, lane_times = lanes[tap.event], times[tap.event]
        for i in range(bisect_left(lane_times, start), len(lane)):
            if lane_times[i] - start > window:
                break
            if lane[i].id not in used:
                used.add(lane[i].id)
                matches[tap.id] = lane[i].id
                break
    return matches


def summarize(station_id: str, checkins: list[CheckinEvent], owners: dict[str, str],
              now: datetime, window: timedelta = timedelta(hours=24),
              crossings: list[CrossingEvent] | None = None) -> CheckinSummary:
    """owners maps a visit session to an account id, for linked visits only. crossings are
    the station's entrance crossings, used only to match taps (never changed or counted)."""
    start = now - window
    entries = [c for c in checkins if c.event == "in"]
    recent = [c for c in entries if start <= _utc(c.ts) <= now]

    last: dict[str, CheckinEvent] = {}
    for c in sorted(checkins, key=lambda c: (_utc(c.ts), c.id)):
        last[c.session] = c
    inside_now = [c for c in last.values()
                  if c.event == "in" and now - _utc(c.ts) < SESSION_EXPIRY]
    inside = len(inside_now)

    matches = match_taps(checkins, crossings or [])
    matched_inside = [c for c in inside_now if c.id in matches]
    recent_taps = [c for c in checkins
                   if c.event in ("in", "out") and start <= _utc(c.ts) <= now]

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
        with_activity_inside=len(matched_inside),
        with_activity_by_activity=dict(Counter(c.activity for c in matched_inside)),
        taps_matched=sum(1 for c in recent_taps if c.id in matches),
        taps_unmatched=sum(1 for c in recent_taps if c.id not in matches),
    )
