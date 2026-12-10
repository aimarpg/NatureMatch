"""Send fresh, deterministic demonstration observations to the station API."""

import argparse
from datetime import UTC, datetime

import httpx
from pydantic import ValidationError

from naturematch.common.models import IngestionBatch, Observation, Quality
from naturematch.station.acquisition import post_ingestion_batch

DEMO_CONDITIONS = {
    "demo-campus": {"noise": (100, "ADC counts"), "occupancy": (2, "people")},
    "demo-plaza": {"noise": (850, "ADC counts"), "occupancy": (14, "people")},
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", required=True, help="Base URL of the NatureMatch API")
    parser.add_argument("--station-id", required=True, choices=DEMO_CONDITIONS)
    args = parser.parse_args()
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
        receipt = post_ingestion_batch(args.api_url, batch)
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError) as exc:
        parser.exit(1, f"Could not publish demo observations: {exc}\n")
    print(f"{args.station_id}: {receipt.accepted_observations} simulated observations accepted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
