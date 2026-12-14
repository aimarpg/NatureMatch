"""Send fresh, deterministic demonstration observations to the station API."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import ValidationError

from naturematch.common.models import IngestionBatch, Observation, Quality
from naturematch.station.acquisition import post_ingestion_batch
from naturematch.station.main import StationEnvironment

GREEN_PLAZA_CONDITIONS = {"noise": (850, "ADC counts"), "occupancy": (14, "people")}

DEMO_CONDITIONS = {
    "demo-campus": {"noise": (100, "ADC counts"), "occupancy": (2, "people")},
    "demo-plaza": GREEN_PLAZA_CONDITIONS,
    "NM-02": GREEN_PLAZA_CONDITIONS,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", help="API URL override (defaults to API_URL or station.env)")
    parser.add_argument("--station-id", required=True, choices=DEMO_CONDITIONS)
    args = parser.parse_args()
    api_url = (args.api_url or "").strip()
    if not api_url:
        settings = StationEnvironment(
            _env_file=Path.home() / ".config/naturematch/station.env",
            _env_ignore_empty=True,
        )
        api_url = (settings.api_url or "").strip()
    try:
        url = httpx.URL(api_url)
    except httpx.InvalidURL:
        parser.error("set a valid API_URL in station.env or pass --api-url")
    if url.scheme not in {"http", "https"} or not url.host:
        parser.error("API URL must include http:// or https:// and a host. Set API_URL or pass --api-url.")

    readings = {
        "light": (800, "ADC counts"),
        "temperature": (22, "C"),
        "humidity": (52, "%"),
        **DEMO_CONDITIONS[args.station_id],
    }
    observed_at = datetime.now(UTC)
    batch = IngestionBatch(
        observations=[
            Observation(
                station_id=args.station_id,
                metric=metric,
                value=value,
                unit=unit,
                ts=observed_at,
                quality=Quality.SIMULATED,
            )
            for metric, (value, unit) in readings.items()
        ]
    )
    try:
        receipt = post_ingestion_batch(api_url, batch)
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError) as exc:
        parser.exit(1, f"Could not publish demo observations: {exc}\n")
    print(f"{args.station_id}: {receipt.accepted_observations} simulated observations accepted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
