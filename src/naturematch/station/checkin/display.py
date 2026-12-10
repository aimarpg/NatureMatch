"""What the station LCD shows for check-ins: "Welcome!" on entry, "Goodbye!" on exit.

Lines longer than 16 characters rotate (scroll left in a loop) so the whole sentence can be
read: the start stays still for PAUSE_S, then one character moves every STEP_S. Shorter lines
are centred and do not move. A message stays until it has rotated once and at least
`hold_s` seconds have passed, then the waiting text returns (it keeps rotating).

Nothing personal is shown (no session, no activity, no account). Expired sessions show
nothing: nobody is at the reader. A failing LCD never stops the check-in: errors are logged
and the next write retries.
"""
import logging
import time
from collections.abc import Callable

from naturematch.common.models import CheckinEvent
from naturematch.station.actuators.lcd import COLUMNS, fit

log = logging.getLogger("naturematch.checkin")

IDLE = ("NatureMatch", "Tap your phone here to check in or out")
WELCOME = ("Welcome!", "Enjoy your visit to the park")
GOODBYE = ("Goodbye!", "Thanks for your visit - see you soon")
ALREADY_IN = ("Welcome!", "You are already checked in")  # repeated entry for an active session

STEP_S = 0.4    # slower than the LCD's response time, so letters stay sharp while moving
PAUSE_S = 1.5   # time to read the start before it moves
GAP = "   "     # space between the end of the sentence and its start coming round again


def frame(text: str, steps: int) -> str:
    """The 16 visible characters of `text` after `steps` rotation steps."""
    text = fit(text).rstrip() if len(text) <= COLUMNS else text
    if len(text) <= COLUMNS:
        return text.center(COLUMNS)
    loop = text + GAP
    start = steps % len(loop)
    return fit((loop + loop)[start:start + COLUMNS])


def rotation_s(lines: tuple[str, str]) -> float:
    """Time for the longest line to rotate once and come back to its start."""
    longest = max((len(line) + len(GAP) for line in lines if len(line) > COLUMNS), default=0)
    return PAUSE_S + longest * STEP_S if longest else 0.0


class CheckinDisplay:
    def __init__(self, screen, hold_s: float = 5.0,
                 clock: Callable[[], float] = time.monotonic):
        self.screen = screen
        self.hold_s = hold_s
        self.clock = clock
        self.lines = IDLE
        self._since = clock()
        self._until: float | None = None
        self._shown: tuple[str, str] | None = None
        self._failing = False
        self._render()

    def _steps(self) -> int:
        moving = self.clock() - self._since - PAUSE_S
        return 0 if moving < 0 else int(moving / STEP_S) + 1

    def _render(self) -> None:
        steps = self._steps()
        wanted = (frame(self.lines[0], steps), frame(self.lines[1], steps))
        if wanted == self._shown:
            return              # unchanged: no write, so no flicker
        try:
            self.screen.write(*wanted)
        except OSError as error:
            if not self._failing:
                log.warning("LCD write failed, check-ins continue without it: %s", error)
            self._failing = True
            self._shown = None
            return
        if self._failing:
            log.info("LCD works again")
        self._failing = False
        self._shown = wanted

    def _show(self, lines: tuple[str, str], until: float | None) -> None:
        self.lines = lines
        self._since = self.clock()
        self._until = until
        self._render()

    def event(self, event: CheckinEvent | None) -> None:
        """Show the result of one tap. None means a repeated entry for an active session."""
        if event is None:
            lines = ALREADY_IN
        elif event.event == "in":
            lines = WELCOME
        elif event.event == "out":
            lines = GOODBYE
        else:
            return
        self._show(lines, self.clock() + max(self.hold_s, rotation_s(lines)))

    def tick(self) -> None:
        """Call often (every poll) from the reader loop: moves the text and restores the
        waiting text when the message time is over."""
        if self._until is not None and self.clock() >= self._until:
            self._show(IDLE, None)
        else:
            self._render()

    def close(self) -> None:
        try:
            self.screen.write("", "")
        except OSError:
            pass
        self.screen.close()
