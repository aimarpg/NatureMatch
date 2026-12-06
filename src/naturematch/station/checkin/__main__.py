"""Check-in reader loop.

    python -m naturematch.station.checkin --config config/station.yaml
    python -m naturematch.station.checkin --simulate        # no hardware; simulated phones

Events are appended to a local JSONL spool (default data/checkins.jsonl) and printed.
Sending them to the API is not implemented yet.
"""
import argparse
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from naturematch.common import logging as nmlog
from naturematch.common.config import load_yaml
from naturematch.common.models import CheckinEvent, Quality

from .iso14443 import PcdError
from .protocol import BadResponse, NothingPrepared, NotNatureMatch, PhoneMessage
from .reader import read_phone
from .sessions import SessionTracker

log = logging.getLogger("naturematch.checkin")


def load_spool(path: Path) -> list[CheckinEvent]:
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(CheckinEvent.model_validate_json(line))
    return events


def append_spool(path: Path, events: list[CheckinEvent]) -> None:
    if not events:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for event in events:
            f.write(event.model_dump_json() + "\n")


def report(events: list[CheckinEvent]) -> None:
    for e in events:
        extra = "" if e.matched else " (no matching entry here)"
        # Only a short prefix of the random session is logged.
        log.info("%s %s session %s... [%s]%s", e.event.upper(), e.activity, e.session[:4],
                 e.quality.value, extra)


class Station:
    def __init__(self, tracker: SessionTracker, spool: Path):
        self.tracker = tracker
        self.spool = spool

    def record(self, message: PhoneMessage) -> None:
        now = datetime.now(UTC)
        events = self.tracker.expire(now)
        event = self.tracker.handle(message, now)
        if event is None:
            log.info("repeated entry for an active session: ignored")
        else:
            events.append(event)
        append_spool(self.spool, events)
        report(events)

    def tick(self) -> None:
        events = self.tracker.expire(datetime.now(UTC))
        append_spool(self.spool, events)
        report(events)


def explain(error: Exception) -> None:
    if isinstance(error, NothingPrepared):
        log.info("NatureMatch app found, but no entry or exit was prepared")
    elif isinstance(error, NotNatureMatch):
        log.info("ignored: %s (status 6a82 = NatureMatch app not installed on this phone)",
                 error)
    elif isinstance(error, (BadResponse, PcdError)):
        log.warning("read failed, nothing recorded: %s", error)
    else:
        raise error


def run_simulated(station: Station) -> None:
    from .simulated import demo_sequence

    log.warning("SIMULATED phones: this does not test the RFID 2 reader or a real phone")
    for description, phone in demo_sequence():
        log.info("-- %s", description)
        try:
            station.record(read_phone(phone))
        except Exception as error:  # explain() re-raises unknown errors
            explain(error)
    log.info("active check-ins per activity (not occupancy): %s", station.tracker.active_counts())


def open_chip(bus: int, address: int):
    from .ws1850s import WS1850S

    try:
        chip = WS1850S(bus=bus, address=address)
        version = chip.version()
    except ImportError as error:
        raise SystemExit("smbus2 is missing. On the Pi run: pip install smbus2") from error
    except FileNotFoundError as error:
        raise SystemExit(f"I2C bus {bus} not found ({error}). Enable I2C: sudo raspi-config "
                         "-> Interface Options -> I2C, then reboot.") from error
    except OSError as error:
        raise SystemExit(f"No answer from the RFID 2 at {address:#04x} on I2C bus {bus} "
                         f"({error}). Check the cable and run: i2cdetect -y {bus}") from error
    log.info("RFID 2 on I2C bus %d address %#04x, version register %#04x",
             bus, address, version)
    return chip


def run_diagnose(bus: int, address: int, poll_s: float) -> None:
    from .reader import diagnose

    chip = open_chip(bus, address)
    log.info("DIAGNOSE mode: tap a card or phone. Nothing is registered. Ctrl+C to stop.")
    while True:
        try:
            lines = diagnose(chip)
        except PcdError as error:
            lines = [f"activation failed: {error}"]
        if lines:
            for line in lines:
                log.info("  %s", line)
            log.info("  -- remove the phone or card, then tap again")
            chip.reset_field(0.5)
        time.sleep(poll_s)


def run_hardware(station: Station, bus: int, address: int, poll_s: float) -> None:
    from .reader import PhoneReader

    chip = open_chip(bus, address)
    log.info("waiting for phones. Ctrl+C to stop.")
    reader = PhoneReader(chip)
    last_tick = 0.0
    while True:
        try:
            message = reader.poll()
            if message is not None:
                station.record(message)
        except Exception as error:  # explain() re-raises unknown errors
            explain(error)
            chip.reset_field()
        if time.monotonic() - last_tick > 30:
            station.tick()
            last_tick = time.monotonic()
        time.sleep(poll_s)


def main() -> None:
    ap = argparse.ArgumentParser(description="NatureMatch check-in reader (RFID 2 + Android app)")
    ap.add_argument("--config", default="config/station.yaml")
    ap.add_argument("--simulate", action="store_true", help="use simulated phones, no hardware")
    ap.add_argument("--diagnose", action="store_true",
                    help="describe each tap step by step; registers nothing")
    ap.add_argument("--spool", help="JSONL file for events (overrides the config)")
    args = ap.parse_args()
    nmlog.setup()

    config_path = Path(args.config)
    if not config_path.exists() and (args.simulate or args.diagnose):
        config_path = Path("config/station.example.yaml")
    if not config_path.exists():
        raise SystemExit(f"{config_path} not found. Copy config/station.example.yaml to "
                         "config/station.yaml and set checkin.enabled: true")
    cfg = load_yaml(config_path)
    checkin = cfg.get("checkin") or {}
    bus = int(checkin.get("i2c_bus", 1))
    address = int(str(checkin.get("i2c_address", "0x28")), 0)
    poll_s = float(checkin.get("poll_s", 0.2))

    if args.diagnose:
        run_diagnose(bus, address, poll_s)
        return
    if not args.simulate and not checkin.get("enabled", False):
        raise SystemExit(f"checkin.enabled is false in {config_path}: set it to true")

    spool = Path(args.spool or checkin.get("spool", "data/checkins.jsonl"))
    if args.simulate and not args.spool:
        spool = spool.with_name(spool.stem + ".simulated.jsonl")
    tracker = SessionTracker(
        cfg["station_id"],
        expiry=timedelta(hours=float(checkin.get("session_expiry_h", 4))),
        quality=Quality.SIMULATED if args.simulate else Quality.OK,
    )
    tracker.restore(load_spool(spool))
    station = Station(tracker, spool)
    station.tick()
    log.info("station %s, events -> %s", cfg["station_id"], spool)

    if args.simulate:
        run_simulated(station)
    else:
        run_hardware(station, bus, address, poll_s)


if __name__ == "__main__":
    main()
