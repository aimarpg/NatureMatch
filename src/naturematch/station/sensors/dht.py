"""Grove DHT11/DHT22 adapter with one-shot, experimental readings."""
from __future__ import annotations

import logging
import math
from collections.abc import Callable

from naturematch.common.models import Observation, Quality

from .base import Sensor

logger = logging.getLogger(__name__)


class DhtSensor(Sensor):
    name = "dht"

    def __init__(
        self,
        station_id: str,
        *,
        model: str = "11",
        pin: int = 16,
        read_once: Callable[[], tuple[object, object]] | None = None,
    ) -> None:
        if model not in {"11", "22"}:
            raise ValueError("model must be '11' or '22'")
        if not 0 <= pin <= 27:
            raise ValueError("pin must be a BCM GPIO number between 0 and 27")
        self.station_id = station_id
        self.model = model
        self.pin = pin
        self.read_once = read_once
        self._sensor = None

    def read(self) -> list[Observation]:
        try:
            if self.read_once is None:
                if self._sensor is None:
                    import seeed_dht

                    self._sensor = seeed_dht.DHT(self.model, self.pin)
                    if not callable(getattr(self._sensor, "_read", None)):
                        raise RuntimeError("DHT driver has no single-attempt _read() method")
                self.read_once = self._sensor._read
            result = self.read_once()
            if not isinstance(result, tuple) or len(result) != 2:
                raise ValueError("DHT read must return humidity and temperature")
            humidity, temperature = result
        except (TypeError, ValueError) as exc:
            logger.warning("Invalid DHT reading: %s", exc)
            return self._missing_observations(Quality.INVALID)
        except Exception:
            logger.exception("Could not read DHT%s sensor on BCM %s", self.model, self.pin)
            return self._missing_observations(Quality.MISSING)

        if humidity is None:
            logger.warning("DHT%s returned no reading: %s", self.model, temperature)
            return self._missing_observations(Quality.MISSING)

        low_t, high_t = (0, 50) if self.model == "11" else (-40, 80)
        low_h, high_h = (20, 90) if self.model == "11" else (0, 100)
        try:
            valid = (
                math.isfinite(humidity)
                and math.isfinite(temperature)
                and low_h <= humidity <= high_h
                and low_t <= temperature <= high_t
            )
        except (TypeError, ValueError):
            valid = False

        if not valid:
            logger.warning("DHT%s returned an invalid value pair", self.model)
            return self._missing_observations(Quality.INVALID)

        return [
            self.observation("temperature", temperature, "C", Quality.EXPERIMENTAL),
            self.observation("humidity", humidity, "%", Quality.EXPERIMENTAL),
        ]

    def _missing_observations(self, quality: Quality) -> list[Observation]:
        return [
            self.observation("temperature", None, "C", quality),
            self.observation("humidity", None, "%", quality),
        ]
