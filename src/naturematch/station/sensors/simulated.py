import random

from naturematch.common.models import Observation, Quality

from .base import Sensor


class SimulatedSensor(Sensor):
    name = "simulated"

    def __init__(self, station_id: str) -> None:
        self.station_id = station_id

    def read(self) -> list[Observation]:
        return [
            self.observation("temperature", random.uniform(18, 25), "C", Quality.SIMULATED),
            self.observation("humidity", random.uniform(40, 70), "%", Quality.SIMULATED),
            self.observation("noise", random.randint(0, 4095), "ADC counts", Quality.SIMULATED),
            self.observation("light", random.randint(0, 4095), "ADC counts", Quality.SIMULATED),
        ]
