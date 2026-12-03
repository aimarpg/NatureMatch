"""Grove analog sound sensor adapter; values are experimental ADC counts, not dB."""

from .adc import ADCReader, GroveADCSensor


class SoundSensor(GroveADCSensor):
    name = "sound"
    metric = "noise"

    def __init__(
        self,
        station_id: str,
        *,
        channel: int = 0,
        address: int = 0x08,
        adc: ADCReader | None = None,
    ) -> None:
        super().__init__(station_id, channel=channel, address=address, adc=adc)
