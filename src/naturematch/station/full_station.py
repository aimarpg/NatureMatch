"""Run environmental sensing, entrance counting, and NFC/LCD together on one station."""

import argparse
import fcntl
import logging
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from yaml import YAMLError

from naturematch.common import logging as nmlog
from naturematch.common.config import load_ultrasonic_pins, load_yaml
from naturematch.station.checkin.upload import CheckinOutbox
from naturematch.station.main import StationEnvironment

logger = logging.getLogger(__name__)


def launch(
    config_path: Path, station_id: str, api_url: str, data: Path, initial_count: int,
    *, simulate: bool, log_ultrasonic: bool = False,
) -> int:
    workers: dict[str, subprocess.Popen] = {}
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    def start(name: str, module: str, *args: str, **streams) -> subprocess.Popen:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", module, "--config", str(config_path), *args],
            start_new_session=True,
            **streams,
        )
        workers[name] = process
        return process

    delivery = ("--api-url", api_url)
    identity = ("--station-id", station_id)
    counter = (
        "--initial-count", str(initial_count), "--summary", *delivery,
        "--outbox", str(data / "station-outbox.sqlite3"),
    )
    checkin_outbox = data / "checkin-outbox.sqlite3"
    handlers = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        if simulate:
            start(
                "people counter", "naturematch.tools.count_people", *counter,
                "--simulate", "--demo-station-id", station_id,
                "--a-enter-cm", "40", "--a-clear-cm", "100",
                "--b-enter-cm", "40", "--b-clear-cm", "100",
            )
        else:
            log_args = ("--log-jsonl", str(data / "ultrasonic-pairs.jsonl")) if log_ultrasonic else ()
            reader = start(
                "ultrasonic reader", "naturematch.tools.hardware.read_ultrasonic_pair",
                *identity, "--continuous", "--interval", "0.1", *log_args, stdout=subprocess.PIPE,
            )
            with reader.stdout as pairs:
                start(
                    "people counter", "naturematch.tools.count_people",
                    *counter, "--auto-calibrate", stdin=pairs,
                )

        start(
            "environment", "naturematch.station.main", *identity, *delivery, "--show-readings",
            "--outbox", str(data / "environment-outbox.sqlite3"),
            *(("--simulate", "--once") if simulate else ()),
        )
        start(
            "NFC/LCD", "naturematch.station.checkin", *identity, *delivery,
            "--spool", str(data / "checkins.jsonl"), "--outbox", str(checkin_outbox),
            *(("--simulate",) if simulate else ()),
        )

        failed = False
        while not stopping:
            for name, process in list(workers.items()):
                code = process.poll()
                if code is None:
                    continue
                del workers[name]
                if not simulate or code != 0:
                    logger.error("%s exited with status %d", name, code)
                    failed = True
                    if not simulate:
                        return 1
            if not workers:
                if checkin_outbox.exists() and CheckinOutbox(checkin_outbox).pending():
                    failed = True
                return int(failed)
            time.sleep(0.1)
        return 130
    finally:
        if workers:
            logger.info("Stopping station; allowing queued writes to finish")
        for name, process in workers.items():
            # The live counter drains the pipe and shuts down when its reader ends.
            if not simulate and name == "people counter":
                continue
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
        deadline = time.monotonic() + 12
        for name, process in workers.items():
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                logger.warning("%s did not stop in time; terminating it", name)
                process.kill()
                process.wait()
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Station YAML (default: config/station.yaml)")
    parser.add_argument("--api-url", help="API base URL (required explicitly with --simulate)")
    parser.add_argument(
        "--env-file", type=Path, default=Path.home() / ".config/naturematch/station.env",
        help="Local API_URL settings file",
    )
    parser.add_argument("--initial-count", type=int, help="Known headcount at startup (live runs)")
    parser.add_argument(
        "--data-dir", type=Path, help="Directory for this station's queues and spool",
    )
    parser.add_argument(
        "--simulate", action="store_true", help="Run one labeled software test without hardware",
    )
    parser.add_argument(
        "--log-ultrasonic", action="store_true",
        help="Append live ultrasonic pairs to ultrasonic-pairs.jsonl in the data directory",
    )
    args = parser.parse_args(argv)
    if args.simulate and args.log_ultrasonic:
        parser.error("--log-ultrasonic requires a live run")
    if not args.simulate and (args.initial_count is None or args.initial_count < 0):
        parser.error("--initial-count must be a known nonnegative headcount for a live run")
    if args.simulate and args.initial_count not in (None, 0):
        parser.error("the simulated visit starts from an empty area")
    if args.simulate and not args.api_url:
        parser.error("--simulate requires an explicit --api-url for your test API")

    config_path = (args.config or Path(
        "config/station.example.yaml" if args.simulate else "config/station.yaml"
    )).expanduser()
    try:
        cfg = load_yaml(config_path)
        if not isinstance(cfg, dict):
            raise ValueError("station configuration must be a YAML mapping")
        load_ultrasonic_pins(config_path)
        station_id = "demo-full-station" if args.simulate else cfg.get("station_id")
        if not isinstance(station_id, str) or not station_id.strip():
            raise ValueError("station_id must be a nonempty string")
        if not args.simulate:
            if cfg.get("simulate", False):
                raise ValueError("set simulate: false in the YAML for a live run")
            if not cfg.get("checkin", {}).get("enabled", False):
                raise ValueError("set checkin.enabled: true for the full station")
        api_url = args.api_url
        if not api_url:
            settings = StationEnvironment(_env_file=args.env_file.expanduser())
            api_url = settings.api_url or cfg.get("api_url")
        if not isinstance(api_url, str):
            raise ValueError("set API_URL or supply --api-url")
        url = urlsplit(api_url)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("API URL must start with http:// or https:// and include a host")
    except (AttributeError, OSError, TypeError, ValueError, YAMLError) as exc:
        parser.error(f"invalid station configuration: {exc}")

    nmlog.setup()
    data = (args.data_dir or Path(
        "data/demo-full-station" if args.simulate else "data/full-station"
    )).expanduser()
    logger.info(
        "%s station %s; local queues and NFC spool in %s",
        "SIMULATED" if args.simulate else "Starting", station_id, data,
    )
    try:
        data.mkdir(parents=True, exist_ok=True)
        with (data / ".station.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                logger.error("Another full station is already using %s", data)
                return 1
            return launch(
                config_path, station_id, api_url, data, args.initial_count or 0,
                simulate=args.simulate, log_ultrasonic=args.log_ultrasonic,
            )
    except OSError as exc:
        logger.error("Could not start station: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
