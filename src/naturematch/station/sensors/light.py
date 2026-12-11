"""Grove analog light sensor adapter; values are experimental ADC counts, not lux."""

from .adc import ADCReader, GroveADCSensor


class LightSensor(GroveADCSensor):
    name = "light"
    metric = "light"

    def __init__(
        self,
        station_id: str,
        *,
        channel: int = 2,
        address: int = 0x08,
        adc: ADCReader | None = None,
    ) -> None:
        super().__init__(station_id, channel=channel, address=address, adc=adc)
