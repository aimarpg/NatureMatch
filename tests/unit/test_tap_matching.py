"""Matching voluntary NFC taps with the entrance crossing that follows them (simulated data)."""
from datetime import UTC, datetime, timedelta

from naturematch.common.models import CheckinEvent, CrossingEvent
from naturematch.service.checkin_summary import match_taps, summarize

T0 = datetime(2026, 12, 10, 12, tzinfo=UTC)
S1, S2, S3 = "0123456789abcdef", "fedcba9876543210", "00112233aabbccdd"


def tap(i, session, kind, seconds, activity="quiet_studying"):
    return CheckinEvent(id=f"t{i}", station_id="NM-01", session=session, activity=activity,
                        event=kind, ts=T0 + timedelta(seconds=seconds))


def cross(i, direction, seconds):
    return CrossingEvent(id=f"x{i}", station_id="NM-01", direction=direction,
                         ts=T0 + timedelta(seconds=seconds))


def test_entry_and_exit_taps_match_the_next_crossing_in_the_same_direction():
    taps = [tap(1, S1, "in", 0), tap(2, S1, "out", 600)]
    crossings = [cross(1, "in", 6), cross(2, "out", 590), cross(3, "out", 612)]
    # The exit crossing before the exit tap (590 s) is someone else's.
    assert match_taps(taps, crossings) == {"t1": "x1", "t2": "x3"}


def test_slow_walkers_fast_walkers_and_pauses():
    taps = [tap(1, S1, "in", 0), tap(2, S2, "in", 100), tap(3, S3, "in", 200)]
    crossings = [cross(1, "in", 0), cross(2, "in", 120), cross(3, "in", 221)]
    # 0 s: immediate; 20 s: at the limit; 21 s: paused too long, left unmatched.
    assert match_taps(taps, crossings) == {"t1": "x1", "t2": "x2"}


def test_a_crossing_is_used_once_and_a_reversal_is_not_an_entry():
    taps = [tap(1, S1, "in", 0), tap(2, S2, "in", 1)]
    # One person crossed in, then someone walked out: only one entry tap can match.
    crossings = [cross(1, "in", 5), cross(2, "out", 8)]
    assert match_taps(taps, crossings) == {"t1": "x1"}


def test_group_crossings_match_taps_in_order():
    taps = [tap(1, S1, "in", 0), tap(2, S2, "in", 2)]
    crossings = [cross(1, "in", 4), cross(2, "in", 5), cross(3, "in", 6)]
    assert match_taps(taps, crossings) == {"t1": "x1", "t2": "x2"}


def test_summary_shows_activity_of_people_inside_without_changing_counts():
    taps = [
        tap(1, S1, "in", 0, "quiet_studying"),
        tap(2, S2, "in", 30, "socialising"),
        tap(3, S3, "in", 60, "socialising"),     # never crossed: not counted as inside
        tap(4, S2, "out", 900, "socialising"),   # S2 left through the entrance
    ]
    crossings = [cross(1, "in", 3), cross(2, "in", 40), cross(3, "in", 41), cross(4, "out", 905)]
    now = T0 + timedelta(minutes=20)
    s = summarize("NM-01", taps, {}, now, crossings=crossings)
    assert s.checked_in_now == 2                 # S1 and S3 checked in (voluntary count)
    assert s.with_activity_inside == 1           # only S1's tap was followed by a crossing
    assert s.with_activity_by_activity == {"quiet_studying": 1}
    assert (s.taps_matched, s.taps_unmatched) == (3, 1)
    assert len(crossings) == 4                   # crossings are only read, never changed


def test_without_crossings_nothing_is_matched():
    s = summarize("NM-01", [tap(1, S1, "in", 0)], {}, T0 + timedelta(minutes=1))
    assert s.checked_in_now == 1 and s.with_activity_inside == 0 and s.taps_unmatched == 1


def test_expired_sessions_are_not_inside_even_if_matched():
    s = summarize("NM-01", [tap(1, S1, "in", 0)], {}, T0 + timedelta(hours=5),
                  crossings=[cross(1, "in", 2)])
    assert s.with_activity_inside == 0
