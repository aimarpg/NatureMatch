"""Sample environmental sensors and deliver observations to the NatureMatch API."""

import argparse
import logging
import math
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict
from yaml import YAMLError

from naturematch.common import logging as nmlog
from naturematch.common.config import load_yaml
from naturematch.common.models import IngestionBatch
from naturematch.station.acquisition import collect_observations
from naturematch.station.sensors.base import Sensor
from naturematch.station.sensors.dht import DhtSensor
from naturematch.station.sensors.light import LightSensor
from naturematch.station.sensors.simulated import SimulatedSensor
from naturematch.station.sensors.sound import SoundSensor
from naturematch.station.spool import OutboxSender, SQLiteOutbox

logger = logging.getLogger(__name__)


class StationEnvironment(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    api_url: str | None = None


def build_sensors(station_id: str, config: dict, *, simulate: bool) -> list[Sensor]:
    if simulate:
        return [SimulatedSensor(station_id)]

    for unsupported in ("uv", "air"):
        if config.get(unsupported, {}).get("enabled", False):
            raise ValueError(f"{unsupported} sensing is not supported by this runner")

    sensors: list[Sensor] = []
    dht = config.get("dht", {})
    if dht.get("enabled", False):
        sensors.append(DhtSensor(station_id, model=str(dht.get("model", "11")), pin=dht["pin"]))

    for name, adapter in (("light", LightSensor), ("sound", SoundSensor)):
        analog = config.get(name, {})
        if analog.get("enabled", False):
            sensors.append(
                adapter(station_id, channel=analog["adc_channel"],
                        address=analog.get("adc_address", 0x08))
            )

    if not sensors:
        raise ValueError("enable a supported environmental sensor or use --simulate")
    return sensors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/station.yaml")
    parser.add_argument(
        "--env-file", type=Path, default=Path.home() / ".config/naturematch/station.env",
        help="Local API_URL settings file (default: ~/.config/naturematch/station.env)",
    )
    parser.add_argument("--api-url", help="Override the API base URL")
    parser.add_argument("--station-id", help="Override the station identifier in the YAML")
    parser.add_argument("--outbox", type=Path, default=Path("data/environment-outbox.sqlite3"))
    parser.add_argument("--simulate", action="store_true", help="Generate labeled demo readings")
    parser.add_argument("--once", action="store_true", help="Sample once and attempt delivery")
    parser.add_argument("--show-readings", action="store_true", help="Log each reading and quality")
    args = parser.parse_args(argv)

    try:
        config = load_yaml(args.config)
        if not isinstance(config, dict):
            raise ValueError("station configuration must be a YAML mapping")
        station_id = args.station_id if args.station_id is not None else config.get("station_id")
        if not isinstance(station_id, str) or not station_id.strip():
            raise ValueError("station_id must be a nonempty string")
        interval = float(config.get("sampling", {}).get("environment_s", 10))
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("sampling.environment_s must be finite and positive")
        settings = StationEnvironment(_env_file=args.env_file.expanduser())
        api_url = args.api_url or settings.api_url or config.get("api_url")
        if not isinstance(api_url, str):
            raise ValueError("set API_URL or supply --api-url")
        url = urlsplit(api_url)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("API URL must start with http:// or https:// and include a host")
        sensors = build_sensors(
            station_id,
            config.get("sensors", {}),
            simulate=args.simulate or config.get("simulate", False),
        )
    except (AttributeError, KeyError, OSError, TypeError, ValueError, YAMLError) as exc:
        parser.error(f"invalid station configuration: {exc}")

    nmlog.setup()
    outbox = SQLiteOutbox(args.outbox.expanduser())
    sender = OutboxSender(outbox, api_url)
    logger.info(
        "Sampling station %s every %g s (%s)",
        station_id, interval, ", ".join(sensor.name for sensor in sensors),
    )
    sender.start()
    try:
        while True:
            started = monotonic()
            observations = collect_observations(sensors)
            sender.enqueue(IngestionBatch(observations=observations))
            if args.show_readings:
                for obs in observations:
                    logger.info("%s: %s = %s %s [%s]", obs.ts.isoformat(), obs.metric,
                                obs.value, obs.unit, obs.quality.value)
            logger.debug("Queued %d observations for %s", len(observations), station_id)
            if args.once:
                break
            sleep(max(0, interval - (monotonic() - started)))
    except KeyboardInterrupt:
        return 130
    finally:
        sender.stop()

    if outbox.pending():
        logger.warning("Pending batches remain in %s", outbox.path)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
