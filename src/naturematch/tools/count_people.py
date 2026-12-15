"""Count crossings from paired ultrasonic JSON lines or simulated readings."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from statistics import mean

from naturematch.common.models import CrossingEvent, IngestionBatch, Observation, Quality
from naturematch.station.counter.crossing import ZoneCrossingDetector
from naturematch.station.counter.occupancy import Occupancy
from naturematch.station.spool import OutboxSender, SQLiteOutbox

OCCUPANCY_SNAPSHOT_INTERVAL_MS = 60_000
CALIBRATION_PAIRS = 10
AUTO_ENTER_RATIO = 0.8
AUTO_CLEAR_RATIO = 0.9

ZONE_NAMES = {(False, False): "clear", (True, False): "a",
              (True, True): "both", (False, True): "b"}


def _simulated_pairs(station_id, pins, a_distances, b_distances):
    # False selects the clear distance, True selects the occupied distance.
    sequence = (
        (False, False), (True, False), (True, True), (False, True), (False, False),
        (False, True), (True, True), (True, False), (False, False),
    )
    interval = timedelta(milliseconds=200)
    start = datetime.now(UTC) - (len(sequence) - 1) * interval
    for index, (a, b) in enumerate(sequence):
        ts = (start + index * interval).isoformat()
        yield {
            "station_id": station_id,
            "ts": ts,
            "sensors": [
                {
                    "pin_bcm": pin,
                    "ts": ts,
                    "distance": {"value": value, "unit": "cm"},
                    "quality": Quality.SIMULATED,
                }
                for pin, value in zip(pins, (a_distances[a], b_distances[b]))
            ],
        }


def _distance(sensor, sample_quality):
    value = sensor["distance"]["value"]
    if (sensor["quality"] != sample_quality or sensor["distance"]["unit"] != "cm"
            or type(value) not in (int, float) or not 2 <= value <= 350):
        return None
    return value


def _occupied(value, previous, enter_cm, clear_cm):
    if value is None:
        return None
    if value <= enter_cm:
        return True
    if value >= clear_cm:
        return False
    return previous


def _calibrated_thresholds(pairs):
    thresholds = []
    for zone, distances in zip("AB", zip(*pairs)):
        baseline = mean(distances)
        # Keep the existing minimum clear distance of 4 cm for calibration.
        if baseline < 4:
            raise ValueError(f"zone {zone}: {baseline:.1f} cm baseline is too close (minimum 4 cm)")
        enter_cm, clear_cm = baseline * AUTO_ENTER_RATIO, baseline * AUTO_CLEAR_RATIO
        thresholds.extend((enter_cm, clear_cm))
    return tuple(thresholds)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", help="Station YAML for ultrasonic pins (defaults: BCM 5 and 18)"
    )
    parser.add_argument("--simulate", action="store_true", help="Generate one entry and one exit")
    parser.add_argument("--demo-station-id", default="demo-crossings",
                        help="Station ID in simulation mode (default: demo-crossings)")
    parser.add_argument("--initial-count", required=True, type=int, help="Known starting headcount")
    parser.add_argument("--auto-calibrate", action="store_true",
                        help="derive thresholds from 10 consecutive valid pairs with both zones clear")
    for zone in ("a", "b"):
        parser.add_argument(f"--{zone}-enter-cm", type=float,
                            help=f"At or below this distance, zone {zone.upper()} is occupied")
        parser.add_argument(f"--{zone}-clear-cm", type=float,
                            help=f"At or above this distance, zone {zone.upper()} is clear")
    parser.add_argument("--max-crossing-ms", default=2500, type=int,
                        help="Time from first occupied zone to both clear (default: 2500)")
    parser.add_argument("--max-sample-gap-ms", default=500, type=int,
                        help="Maximum time between pair records (default: 500)")
    parser.add_argument("--api-url", help="API base URL; sends confirmed crossings and occupancy")
    parser.add_argument("--outbox", help="SQLite retry queue path (separate default for simulation)")
    parser.add_argument("--summary", action="store_true",
                        help="Show the initial count, crossings and first stale estimate")
    args = parser.parse_args(argv)
    if args.simulate and not args.demo_station_id.strip():
        parser.error("--demo-station-id must not be empty")
    if args.initial_count < 0:
        parser.error("--initial-count must be nonnegative")
    thresholds = args.a_enter_cm, args.a_clear_cm, args.b_enter_cm, args.b_clear_cm
    if args.auto_calibrate:
        if args.simulate or any(value is not None for value in thresholds):
            parser.error("--auto-calibrate requires paired input and cannot be combined with manual thresholds")
        thresholds = None
    elif any(value is None for value in thresholds):
        parser.error("provide all four distance thresholds or use --auto-calibrate")
    elif not (2 <= args.a_enter_cm < args.a_clear_cm <= 350
              and 2 <= args.b_enter_cm < args.b_clear_cm <= 350):
        parser.error("each zone must satisfy 2 <= enter-cm < clear-cm <= 350")
    if args.max_crossing_ms <= 0 or args.max_sample_gap_ms <= 0:
        parser.error("timing limits must be positive")

    pins = (5, 18)
    if args.config:
        from naturematch.common.config import load_ultrasonic_pins

        try:
            pins = load_ultrasonic_pins(args.config)
        except ValueError as exc:
            parser.error(str(exc))

    detector = ZoneCrossingDetector(args.max_crossing_ms)
    occupancy = Occupancy(args.initial_count)
    station_id, previous_ms = None, None
    a, b = None, None
    stale = False
    last_snapshot_ms = None
    calibration_pairs = []
    if args.auto_calibrate:
        print("Calibrating from 10 consecutive valid pairs. Keep both zones clear.", file=sys.stderr)
    sample_quality = Quality.SIMULATED if args.simulate else Quality.EXPERIMENTAL
    if args.simulate:
        records = _simulated_pairs(
            args.demo_station_id, pins,
            (args.a_clear_cm, args.a_enter_cm), (args.b_clear_cm, args.b_enter_cm),
        )
        lines = map(json.dumps, records)
    else:
        lines = sys.stdin

    outbox = None
    sender = None
    if args.api_url:
        default_outbox = (
            "data/demo-crossings-outbox.sqlite3" if args.simulate else "data/station-outbox.sqlite3"
        )
        outbox = SQLiteOutbox(args.outbox or default_outbox)
        sender = OutboxSender(outbox, args.api_url)
        sender.start()

    try:
        for line_number, line in enumerate(lines, 1):
            try:
                record = json.loads(line)
                ts = datetime.fromisoformat(record["ts"])
                if ts.utcoffset() is None:
                    raise ValueError("expected timestamp with an offset")
                now_ms = int(ts.timestamp() * 1000)
                current_station = record["station_id"]
                if not isinstance(current_station, str) or not current_station.strip():
                    raise ValueError("expected a station ID")
                if station_id is not None and station_id != current_station:
                    raise ValueError("expected records from one station")
                station_id = current_station
                outer, inner = record["sensors"]
                if (outer["pin_bcm"], inner["pin_bcm"]) != pins:
                    raise ValueError(
                        f"expected sensors on BCM {pins[0]} (A) and BCM {pins[1]} (B), "
                        "in that order"
                    )

                gap = (previous_ms is not None
                       and not 0 < now_ms - previous_ms <= args.max_sample_gap_ms)
                previous_ms = now_ms
                distance_a = _distance(outer, sample_quality)
                distance_b = _distance(inner, sample_quality)
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                print(f"Invalid paired record on line {line_number}: {exc}", file=sys.stderr)
                return 1

            if thresholds is None:
                if gap or distance_a is None or distance_b is None:
                    calibration_pairs.clear()
                if distance_a is not None and distance_b is not None:
                    calibration_pairs.append((distance_a, distance_b))
                if len(calibration_pairs) == CALIBRATION_PAIRS:
                    try:
                        thresholds = _calibrated_thresholds(calibration_pairs)
                    except ValueError as exc:
                        print(f"Calibration failed: {exc}.", file=sys.stderr)
                        return 1
                    a_enter, a_clear, b_enter, b_clear = thresholds
                    print(
                        f"Calibration ready. A: baseline {a_enter / AUTO_ENTER_RATIO:.1f}, "
                        f"enter {a_enter:.1f}, clear {a_clear:.1f} cm. "
                        f"B: baseline {b_enter / AUTO_ENTER_RATIO:.1f}, "
                        f"enter {b_enter:.1f}, clear {b_clear:.1f} cm.",
                        file=sys.stderr,
                    )
                    a, b = False, False
                    detector.on_zones("clear", now_ms)
                continue

            if gap:
                detector.on_zones("unknown", now_ms)
                a, b = None, None
            a_enter, a_clear, b_enter, b_clear = thresholds
            a = _occupied(distance_a, a, a_enter, a_clear)
            b = _occupied(distance_b, b, b_enter, b_clear)
            zone = ZONE_NAMES.get((a, b), "unknown")
            partial = (distance_a is None) != (distance_b is None)
            crossing = detector.on_zones("partial" if partial else zone, now_ms)
            was_stale = stale
            underflow = crossing == "out" and occupancy.count == 0
            stale = stale or gap or zone == "unknown" or underflow
            current_count = (
                occupancy.apply(crossing)
                if crossing in ("in", "out")
                else occupancy.count
            )
            occupancy_quality = Quality.STALE if stale else sample_quality
            record["zone"] = zone
            record["crossing"] = crossing
            record["occupancy"] = {
                "value": current_count,
                "unit": "people",
                "quality": occupancy_quality,
            }
            publish_snapshot = (
                last_snapshot_ms is None
                or now_ms - last_snapshot_ms >= OCCUPANCY_SNAPSHOT_INTERVAL_MS
                or crossing in ("in", "out")
                or (stale and not was_stale)
            )
            if sender is not None and publish_snapshot:
                event = (
                    [CrossingEvent(station_id=station_id, direction=crossing, ts=ts)]
                    if crossing in ("in", "out")
                    else []
                )
                observation = Observation(
                    station_id=station_id,
                    metric="occupancy",
                    value=current_count,
                    unit="people",
                    ts=ts,
                    quality=occupancy_quality,
                )
                sender.enqueue(IngestionBatch(events=event, observations=[observation]))
            if publish_snapshot:
                last_snapshot_ms = now_ms
            if args.summary:
                if publish_snapshot:
                    label = {"in": "ENTRY", "out": "EXIT"}.get(crossing, "OCCUPANCY")
                    local_time = ts.astimezone().isoformat(sep=" ", timespec="seconds")
                    print(
                        f"{label} | {local_time} | {station_id} | "
                        f"estimated occupancy {current_count} [{occupancy_quality.value}]",
                        flush=True,
                    )
            else:
                print(json.dumps(record, allow_nan=False), flush=True)
    except KeyboardInterrupt:
        return 130
    finally:
        if sender is not None:
            sender.stop()
    if thresholds is None:
        print("Calibration failed: input ended before 10 consecutive valid pairs arrived.", file=sys.stderr)
        return 1
    if station_id is None:
        print("No paired readings received.", file=sys.stderr)
        return 1
    if outbox is not None:
        if outbox.pending():
            print(f"Pending batches remain in {outbox.path}", file=sys.stderr)
            return 1
        print("All queued crossing batches acknowledged by the API.", file=sys.stderr)
    return int(stale)


if __name__ == "__main__":
    raise SystemExit(main())
