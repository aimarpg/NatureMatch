from abc import ABC, abstractmethod
from datetime import datetime

from naturematch.common.models import Observation, Quality


class Sensor(ABC):
    """One sensor = one class. Hardware access stays inside implementations."""
    name: str
    station_id: str

    @abstractmethod
    def read(self) -> list[Observation]: ...

    def observation(
        self,
        metric: str,
        value: float | None,
        unit: str,
        quality: Quality,
        *,
        ts: datetime | None = None,
    ) -> Observation:
        if ts is None:
            return Observation(
                station_id=self.station_id,
                metric=metric,
                value=value,
                unit=unit,
                quality=quality,
            )
        return Observation(
            station_id=self.station_id,
            metric=metric,
            value=value,
            unit=unit,
            quality=quality,
            ts=ts,
        )
