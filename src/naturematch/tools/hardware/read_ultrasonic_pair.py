"""Read two Grove Ultrasonic Distance Sensor V2.0 modules.

Combine sequential experimental distances in one JSON record per pair.
Confirm voltage, wiring and Pi 5 driver compatibility before use.
"""
import argparse
import contextlib
import json
import math
import os
import sys
import time
from datetime import UTC, datetime
from itertools import count
from pathlib import Path


def read_sensor(sensor, pin):
    """Make one attempt, keeping quality and observation time per sensor."""
    quality, error = "experimental", None
    distance = None
    try:
        with contextlib.redirect_stdout(sys.stderr):
            # Public get_distance() retries indefinitely on missing echoes.
            distance = sensor._get_distance()
        if distance is None:
            quality, error = "missing", "No echo reading (driver timeout)"
        elif (isinstance(distance, bool) or not math.isfinite(distance)
              or not 2 <= distance <= 350):
            quality, error = "invalid", "Nonfinite or outside the specified 2-350 cm range"
    except (TypeError, ValueError) as exc:
        quality, error = "invalid", str(exc)
    except (Exception, SystemExit) as exc:
        quality, error = "missing", f"Distance read failed: {exc}"
    if error is not None:
        distance = None
    record = {
        "pin_bcm": pin,
        "ts": datetime.now(UTC).isoformat(),
        "distance": {"value": distance, "unit": "cm"},
        "quality": quality,
    }
    if error is not None:
        record["error"] = error
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="Station YAML for ultrasonic pins (defaults: BCM 5 and 18)")
    parser.add_argument("--station-id", default="sensor-test")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--samples", type=int, default=10, help="Number of pairs (default: 10)")
    mode.add_argument("--continuous", action="store_true", help="Read pairs until stopped")
    parser.add_argument("--interval", type=float, default=2.0,
                        help="Seconds after each pair (minimum: 0.1; default: 2)")
    parser.add_argument("--log-jsonl", type=Path, help="Append a copy of each pair to this file")
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be positive")
    if not math.isfinite(args.interval) or args.interval < 0.1:
        parser.error("--interval must be finite and at least 0.1 seconds")
    if not args.station_id.strip():
        parser.error("--station-id must not be empty")

    pins = (5, 18)
    if args.config:
        from naturematch.common.config import load_ultrasonic_pins

        try:
            pins = load_ultrasonic_pins(args.config)
        except ValueError as exc:
            parser.error(str(exc))

    try:
        with contextlib.redirect_stdout(sys.stderr):
            from grove.grove_ultrasonic_ranger import GroveUltrasonicRanger

            sensors = [(pin, GroveUltrasonicRanger(pin)) for pin in pins]
    except (Exception, SystemExit) as exc:
        print(f"Cannot initialize ultrasonic sensors: {exc}. Check grove.py installation, "
              "Base Hat wiring and Pi 5 driver compatibility.", file=sys.stderr)
        return 1

    try:
        log_file = args.log_jsonl.open("a", encoding="utf-8", buffering=1) if args.log_jsonl else None
    except OSError as exc:
        print(f"Cannot open ultrasonic log: {exc}", file=sys.stderr)
        return 1

    failed = False
    try:
        attempts = count() if args.continuous else range(args.samples)
        for attempt in attempts:
            readings = []
            for index, (pin, sensor) in enumerate(sensors):
                if index:
                    # Initial bench-test spacing; acoustic isolation needs physical validation.
                    time.sleep(0.1)
                reading = read_sensor(sensor, pin)
                readings.append(reading)
                if reading["quality"] != "experimental":
                    failed = True
            record = {
                "station_id": args.station_id,
                "ts": datetime.now(UTC).isoformat(),
                "model": "Grove Ultrasonic Distance Sensor V2.0",
                "sensors": readings,
            }
            line = json.dumps(record, allow_nan=False)
            print(line, flush=True)
            if log_file is not None:
                try:
                    log_file.write(line + "\n")
                except OSError as exc:
                    print(f"Ultrasonic logging stopped: {exc}", file=sys.stderr)
                    with contextlib.suppress(OSError):
                        log_file.close()
                    log_file = None
            if args.continuous or attempt + 1 < args.samples:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Sensor test stopped.", file=sys.stderr)
        return 130
    finally:
        if log_file is not None:
            log_file.close()
    return int(failed)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        # A downstream command stopped reading. Discard buffered stdout on exit.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        raise SystemExit(1) from None
