"""Two-beam crossing state machine. Pure logic: no GPIO, fully unit-testable.

Beam A is outside, beam B inside.  A then B = entry.  B then A = exit.
Anything else (timeout, same beam twice) = incomplete / ignored, count unchanged.
"""
from dataclasses import dataclass


@dataclass
class CrossingDetector:
    max_gap_ms: int = 1500
    _first: str | None = None
    _t0: int = 0

    def on_break(self, beam: str, t_ms: int) -> str | None:
        """Feed a beam interruption. Returns 'in' | 'out' | 'incomplete' | None."""
        if self._first and t_ms - self._t0 > self.max_gap_ms:
            self._first = None
            return "incomplete"
        if self._first is None:
            self._first, self._t0 = beam, t_ms
            return None
        if beam == self._first:          # reversal / retrigger
            self._t0 = t_ms
            return None
        direction = "in" if self._first == "A" else "out"
        self._first = None
        return direction


class ZoneCrossingDetector:
    """Confirm a crossing after traversing two overlapping zones and clearing both."""

    _opposite = {"a": "b", "b": "a"}

    def __init__(self, max_crossing_ms: int):
        self.max_crossing_ms = max_crossing_ms
        self._previous = "unknown"
        self._origin: str | None = None
        self._saw_both = False
        self._started_ms: int | None = None
        self._previous_partial = False
        self._saw_partial = False

    def on_zones(self, zone: str, t_ms: int) -> str | None:
        if zone == "partial":
            # One unreadable sensor can interrupt a crossing with a known direction.
            # Keep the last complete pair as evidence and keep the original deadline.
            if (self._started_ms is not None and self._origin is not None
                    and not self._previous_partial
                    and t_ms - self._started_ms <= self.max_crossing_ms):
                self._previous_partial = self._saw_partial = True
                return None
            zone = "unknown"
        self._previous_partial = False
        previous, self._previous = self._previous, zone
        if self._started_ms is None:
            if previous == "clear" and zone in ("a", "b", "both"):
                self._saw_both = zone == "both"
                self._origin = None if self._saw_both else zone
                self._started_ms = t_ms
                self._saw_partial = False
            return None

        if t_ms - self._started_ms > self.max_crossing_ms or zone == "unknown":
            self._started_ms = None
            return "incomplete"
        if zone == previous:
            return None

        if zone == "clear":
            self._started_ms = None
            if not self._saw_both or self._origin is None:
                return "incomplete"
            if self._saw_partial and previous != self._opposite[self._origin]:
                return "incomplete"
            return "in" if self._origin == "a" else "out"
        if zone == "both":
            self._saw_both = True
        elif not self._saw_both or zone == self._origin:
            self._started_ms = None
            return "incomplete"
        elif self._origin is None:
            # The first single-zone sample was missed. Infer it from the side that cleared last.
            self._origin = self._opposite[zone]
        return None
