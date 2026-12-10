"""Shared single-attempt reader for analog Grove sensors using the Base Hat ADC."""
from __future__ import annotations

import logging
import math
from typing import Protocol

from naturematch.common.models import Observation, Quality

from .base import Sensor

logger = logging.getLogger(__name__)


class ADCReader(Protocol):
    def read_raw(self, channel: int) -> int | float | None: ...


class GroveADCSensor(Sensor):
    unit = "ADC counts"
    metric: str

    def __init__(
        self,
        station_id: str,
        *,
        channel: int,
        address: int,
        adc: ADCReader | None = None,
    ) -> None:
        if not 0 <= channel <= 7:
            raise ValueError("channel must be a Grove Base Hat ADC channel between 0 and 7")
        if not 0x03 <= address <= 0x77:
            raise ValueError("address must be a 7-bit I2C address between 0x03 and 0x77")
        self.station_id = station_id
        self.channel = channel
        self.address = address
        self.adc = adc

    def read(self) -> list[Observation]:
        try:
            if self.adc is None:
                from grove.adc import ADC

                self.adc = ADC(address=self.address)
            value = self.adc.read_raw(self.channel)
        except (Exception, SystemExit):
            logger.exception(
                "Could not read %s sensor on ADC channel %s",
                self.metric,
                self.channel,
            )
            return [self.observation(self.metric, None, self.unit, Quality.MISSING)]

        if value is None:
            logger.warning("No reading from %s sensor on ADC channel %s", self.metric, self.channel)
            return [self.observation(self.metric, None, self.unit, Quality.MISSING)]

        try:
            valid = not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 4095
        except (TypeError, ValueError):
            valid = False

        if not valid:
            logger.warning("Invalid ADC value from %s sensor: %r", self.metric, value)
            return [self.observation(self.metric, None, self.unit, Quality.INVALID)]

        return [self.observation(self.metric, value, self.unit, Quality.EXPERIMENTAL)]
