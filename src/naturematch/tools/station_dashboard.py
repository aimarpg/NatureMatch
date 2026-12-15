"""Follow the full station's console and ultrasonic logs in a terminal dashboard."""

import argparse
import json
import os
import re
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from shutil import get_terminal_size
from unicodedata import east_asian_width

CONSOLE_TAIL_BYTES = 256 * 1024
PAIR_TAIL_BYTES = 16 * 1024
METRICS = (
    ("temperature", "Temperature"), ("humidity", "Humidity"),
    ("light", "Light"), ("noise", "Noise"),
)
SUMMARY = re.compile(
    r"(ENTRY|EXIT|OCCUPANCY) \| (.+?) \| (.+?) \| estimated occupancy (\d+) \[([a-z]+)\]"
)
LOG_LINE = re.compile(r"(\S+ \S+) (\w+) (\S+) (.+)")
START = re.compile(r"(Starting|SIMULATED) station (.+?); local queues and NFC spool in .+")
ENVIRONMENT = re.compile(
    r"(\S+): (temperature|humidity|light|noise) = (\S+) (.*?) \[([a-z]+)\]"
)
NFC_EVENT = re.compile(r"(IN|OUT|EXPIRED) (.+?) session \S+ \[([a-z]+)\](.*)")
NFC_LABEL = {"IN": "Check-in", "OUT": "Check-out", "EXPIRED": "Expired"}

# ANSI colors are applied only in the interactive view.
TEAL, BLUE, GREEN, AMBER, RED, MUTED = 36, 34, 32, 33, 31, 90


@dataclass
class LogTail:
    path: Path
    limit: int
    position: int = 0
    identity: tuple[int, int] | None = None
    pending: bytes = b""
    problem: str = ""

    def read(self) -> tuple[bool, list[str]]:
        """Read complete new lines and detect a replacement or truncation."""
        try:
            with self.path.open("rb") as stream:
                info = os.fstat(stream.fileno())
                identity = info.st_dev, info.st_ino
                reset = self.identity != identity or info.st_size < self.position
                start = 0 if reset else self.position
                if reset or info.st_size - start > self.limit:
                    start = max(start, info.st_size - self.limit)
                    self.pending = b""
                    if start:
                        stream.seek(start - 1)
                        if stream.read(1) != b"\n":
                            stream.readline(self.limit)
                        start = stream.tell()
                stream.seek(start)
                chunk = stream.read(self.limit)
                self.position = stream.tell()
        except OSError as exc:
            self.problem = exc.strerror or str(exc)
            return False, []
        self.problem = ""
        self.identity = identity
        *lines, self.pending = (self.pending + chunk).split(b"\n")
        # A corrupt file without newlines must not grow the buffer indefinitely.
        self.pending = self.pending[-self.limit:]
        return reset, [line.decode("utf-8", errors="replace") for line in lines]


@dataclass(frozen=True)
class Count:
    event: str
    time: datetime
    people: int
    quality: str


@dataclass(frozen=True)
class DistancePair:
    station: str
    time: datetime
    sensors: tuple[tuple[str, str], tuple[str, str]]


def timestamp(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def elapsed(now: datetime, observed: datetime) -> float:
    return max(0, (now - observed).total_seconds())


def utc_time(observed: datetime, *, milliseconds: bool = False) -> str:
    mode = "milliseconds" if milliseconds else "seconds"
    return f"{observed.time().isoformat(timespec=mode)} UTC"


def sensor_reading(sensor: dict) -> tuple[str, str]:
    value, unit = sensor["distance"]["value"], sensor["distance"]["unit"]
    quality = str(sensor["quality"])
    if value is None:
        return "—", quality
    if (type(value) in (float, int) and 2 <= value <= 350 and unit == "cm"
            and quality in {"experimental", "ok", "simulated"}):
        return f"{value:.1f} cm", quality
    return "—", "invalid"


@dataclass
class Dashboard:
    station: str = ""
    phase: str = "Waiting for station"
    started: datetime | None = None
    pair: DistancePair | None = None
    count: Count | None = None
    latest_nfc: str = ""
    crossings: deque[Count] = field(default_factory=lambda: deque(maxlen=6))
    environment: dict[str, tuple[datetime, str, str]] = field(default_factory=dict)
    messages: deque[str] = field(default_factory=lambda: deque(maxlen=16))

    def console_line(self, line: str) -> None:
        # Keep terminal control characters from the log out of the display.
        line = "".join(char for char in line if char.isprintable()).strip()
        if not line:
            return
        if match := SUMMARY.fullmatch(line):
            event, observed, station, people, quality = match.groups()
            try:
                count = Count(event, timestamp(observed), int(people), quality)
            except ValueError:
                return
            self.station, self.count = station, count
            if self.phase == "Waiting for station":
                self.phase = "Monitoring"
            if event != "OCCUPANCY":
                self.crossings.append(count)
            return
        if match := LOG_LINE.fullmatch(line):
            observed, severity, logger, message = match.groups()
            if start := START.fullmatch(message):
                self.phase = "Simulated run" if start[1] == "SIMULATED" else "Starting"
                self.station = start[2]
                try:
                    self.started = timestamp(observed.replace(",", "."))
                except ValueError:
                    self.started = None
                self.count = None
                self.latest_nfc = ""
                self.crossings.clear()
                self.environment.clear()
                self.messages.clear()
            elif message.startswith("Stopping station"):
                self.phase = "Stopping"
            elif severity == "ERROR" and " exited with status " in message:
                self.phase = "Worker stopped"

            if logger == "naturematch.checkin" and (event := NFC_EVENT.fullmatch(message)):
                kind, activity, quality, extra = event.groups()
                message = f"NFC {NFC_LABEL[kind]} · {activity} [{quality}]{extra}"
                self.latest_nfc = f"{observed[11:19]} Pi time · {message}"

            if reading := ENVIRONMENT.fullmatch(message):
                observed_at, metric, value, unit, quality = reading.groups()
                try:
                    observed_at = timestamp(observed_at)
                except ValueError:
                    return
                display_value = "—" if value == "None" else f"{value} {unit}".rstrip()
                self.environment[metric] = (observed_at, display_value, quality)
                return
            line = f"{observed[11:19]} {severity:<7} {message}"
        elif line.startswith("Calibrating"):
            self.phase = "Calibrating"
        elif line.startswith("Calibration ready"):
            self.phase = "Calibrated"
        elif line.startswith("Calibration failed"):
            self.phase = "Calibration failed"
        self.messages.append(line)

    def pair_line(self, line: str) -> None:
        try:
            record = json.loads(line)
            outside, inside = record["sensors"]
            pair = DistancePair(
                str(record["station_id"]), timestamp(record["ts"]),
                (sensor_reading(outside), sensor_reading(inside)),
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            return
        self.pair = pair

    def current_pair(self) -> DistancePair | None:
        pair = self.pair
        if pair and (not self.station or pair.station == self.station):
            if self.started is None or pair.time >= self.started:
                return pair
        return None


def fit(value: str, width: int) -> str:
    """Clip and pad text by terminal cell width."""
    value = "".join(char for char in value if char.isprintable())
    sizes = [2 if east_asian_width(char) in ("W", "F") and char not in "—…" else 1
             for char in value]
    if sum(sizes) <= width:
        return value + " " * (width - sum(sizes))
    used = 0
    for index, size in enumerate(sizes):
        if used + size >= width:
            return value[:index] + "…" + " " * (width - used - 1)
        used += size
    return value


def paint(text: str, color: int, enabled: bool) -> str:
    return f"\x1b[1;{color}m{text}\x1b[0m" if enabled else text


def panel(title: str, rows: list[str], width: int, tone: int, color: bool) -> list[str]:
    label = fit(f" {title}", width - 3).rstrip() + " "
    top = "┌" + label + "─" * (width - 2 - len(label)) + "┐"
    body = [f"│ {fit(row, width - 4)} │" for row in rows]
    return [paint(top, tone, color), *body, "└" + "─" * (width - 2) + "┘"]


def render(state: Dashboard, now: datetime, width: int, height: int, *,
           color: bool, sources: list[str], interactive: bool = False) -> str:
    pair, count = state.current_pair(), state.count
    pair_age = elapsed(now, pair.time) if pair else None
    if pair is None:
        sonar_status = "Waiting for readings"
    elif pair_age > 5:
        sonar_status = f"No new pair · {pair_age:.0f}s old"
    else:
        sonar_status = f"{utc_time(pair.time, milliseconds=True)}"
    phase = f"{state.phase}  |  Sonar {sonar_status}"
    station = state.station or (pair.station if pair else "—")
    title = f" NatureMatch / Station monitor  •  {station}"
    count_value = (f"{count.people} {'person' if count.people == 1 else 'people'}"
                   if count else "Waiting for estimate")
    count_is_old = count is not None and elapsed(now, count.time) > 90
    count_status = count.quality.upper() if count else "—"
    if count_is_old:
        count_status += " · old snapshot"

    distances = pair.sensors if pair else (("—", "waiting"), ("—", "waiting"))
    cards = [
        ("Sensor A · Outside", list(distances[0]), TEAL if distances[0][0] != "—" else AMBER),
        ("Sensor B · Inside", list(distances[1]), BLUE if distances[1][0] != "—" else AMBER),
        ("Occupancy estimate", [count_value, count_status],
         AMBER if count_is_old or not count or count.quality == "stale" else GREEN),
    ]
    crossings = []
    for crossing in reversed(state.crossings):
        observed = crossing.time.strftime("%H:%M:%S")
        row = f"{observed}  {crossing.event:<5}  → {crossing.people}"
        if width >= 100:
            row += f"  [{crossing.quality}]"
        crossings.append(row)
    if not crossings:
        crossings = ["Waiting for a crossing"]
    environmental = []
    for metric, label in METRICS:
        reading = state.environment.get(metric)
        if reading:
            observed, value, quality = reading
            row = f"{label} {value} [{quality}]"
            if width >= 112:
                row += f" · {utc_time(observed)}"
            environmental.append(row)
        else:
            environmental.append(f"{label} —")

    width = max(8, width)
    header = [paint(fit(title, width), TEAL, color), fit(f" {phase}", width)]
    footer = "  |  ".join(sources + (["Ctrl+C close"] if interactive else []))
    nfc_line = f" Voluntary NFC  |  {state.latest_nfc or 'No recent check-in activity'}"
    if width < 68 or height < 19:
        lines = header + [
            fit(f" A {distances[0][0]} [{distances[0][1]}]", width),
            fit(f" B {distances[1][0]} [{distances[1][1]}]", width),
            fit(f" Occupancy  {count_value}  [{count_status}]", width),
            paint(fit(f" Crossings (UTC) · {crossings[0]}", width), GREEN, color),
            fit(nfc_line, width),
        ]
        room = max(0, height - len(lines) - 1)
        recent = [*crossings[1:], *environmental, *list(state.messages)[-4:]][:room]
        lines.extend(fit(f" {line}", width) for line in recent)
    else:
        first_width = (width - 2) // 3
        card_widths = [first_width, first_width, width - 2 - 2 * first_width]
        cards = [panel(name, rows, size, tone, color)
                 for (name, rows, tone), size in zip(cards, card_widths)]
        detail_rows = min(6, max(4, height - 19))
        wide_left = (width - 1) * 44 // 100

        def fill(rows):
            return (rows + [""] * detail_rows)[:detail_rows]

        activity = panel("Recent crossings · UTC", fill(crossings), wide_left, GREEN, color)
        environment = panel(
            "Environment", fill(environmental), width - 1 - wide_left, BLUE, color,
        )
        lines = header + [""] + [" ".join(row) for row in zip(*cards)] + [""]
        lines.extend(" ".join(row) for row in zip(activity, environment))
        lines.append(fit(nfc_line, width))
        messages = list(state.messages) or ["Waiting for console messages"]
        if height - len(lines) >= 5:
            room = height - len(lines) - 4
            lines.append("")
            lines.extend(panel("Station console · Recent messages", messages[-room:],
                               width, MUTED, color))
    lines = lines[:max(0, height - bool(footer))]
    if footer:
        lines.append(fit(footer, width))
    return "\n".join(line.rstrip() for line in lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data/full-station"),
                        help="Directory holding console.log and ultrasonic-pairs.jsonl")
    parser.add_argument("--once", action="store_true", help="Print one snapshot and exit")
    args = parser.parse_args(argv)
    interactive = not args.once and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    if not interactive and not args.once:
        parser.error("live display needs an interactive terminal; use --once for a snapshot")

    data = args.data_dir.expanduser()
    console = LogTail(data / "console.log", CONSOLE_TAIL_BYTES)
    sonar = LogTail(data / "ultrasonic-pairs.jsonl", PAIR_TAIL_BYTES)
    state = Dashboard()
    previous = ""
    if interactive:
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
    try:
        while True:
            reset, lines = console.read()
            if reset:
                state = Dashboard(pair=state.pair)
            for line in lines:
                state.console_line(line)
            reset, lines = sonar.read()
            if reset:
                state.pair = None
            for line in lines:
                state.pair_line(line)
            sources = [f"{tail.path.name}: {tail.problem}" for tail in (console, sonar)
                       if tail.problem]
            if interactive:
                width, height = get_terminal_size((100, 28))
                width = max(8, width - 1)
            else:
                width, height = 112, 28
            screen = render(state, datetime.now(UTC), width, height,
                            color=interactive and "NO_COLOR" not in os.environ,
                            sources=sources, interactive=interactive)
            if args.once:
                print(screen)
                return 0
            if previous != screen:
                sys.stdout.write("\x1b[H" + screen.replace("\n", "\x1b[K\n") + "\x1b[K\x1b[J")
                sys.stdout.flush()
                previous = screen
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        if interactive:
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()


if __name__ == "__main__":
    raise SystemExit(main())
