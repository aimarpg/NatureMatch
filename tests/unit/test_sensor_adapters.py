"""Shared sensor adapters use mocked hardware; no physical readings are tested."""
import logging
import sys
import unittest
from datetime import UTC
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from naturematch.common.models import Quality
from naturematch.station.sensors.dht import DhtSensor
from naturematch.station.sensors.light import LightSensor
from naturematch.station.sensors.sound import SoundSensor


class ADCAdapterTests(unittest.TestCase):
    def test_zero_is_a_valid_experimental_adc_reading(self):
        sensor = LightSensor("station-a", adc=SimpleNamespace(read_raw=lambda _channel: 0))

        observation = sensor.read()[0]

        self.assertEqual(observation.value, 0)
        self.assertEqual(observation.quality, Quality.EXPERIMENTAL)

    def test_light_and_sound_use_common_observation_shape(self):
        light_adc = SimpleNamespace(read_raw=lambda channel: 1234)
        sound_adc = SimpleNamespace(read_raw=lambda channel: 2048)

        light = LightSensor("station-a", channel=2, address=0x08, adc=light_adc).read()[0]
        sound = SoundSensor("station-a", channel=0, address=0x08, adc=sound_adc).read()[0]

        self.assertEqual(
            (light.station_id, light.metric, light.value, light.unit, light.quality),
            ("station-a", "light", 1234, "ADC counts", Quality.EXPERIMENTAL),
        )
        self.assertEqual(
            (sound.station_id, sound.metric, sound.value, sound.unit, sound.quality),
            ("station-a", "noise", 2048, "ADC counts", Quality.EXPERIMENTAL),
        )
        self.assertEqual(light.ts.tzinfo, UTC)
        self.assertIsNotNone(light.id)

    def test_sound_sensor_uses_confirmed_hat_address_by_default(self):
        grove = ModuleType("grove")
        grove.__path__ = []
        grove_adc = ModuleType("grove.adc")
        adc_factory = Mock(return_value=SimpleNamespace(read_raw=lambda _channel: 123))
        grove_adc.ADC = adc_factory

        with patch.dict(sys.modules, {"grove": grove, "grove.adc": grove_adc}):
            observation = SoundSensor("station-a").read()[0]

        adc_factory.assert_called_once_with(address=0x08)
        self.assertEqual(observation.value, 123)

    def test_rejects_invalid_channel_or_i2c_address(self):
        with self.assertRaises(ValueError):
            LightSensor("station-a", channel=8)
        with self.assertRaises(ValueError):
            SoundSensor("station-a", address=0x02)

    def test_adc_missing_and_invalid_values_remain_distinct_from_zero(self):
        for reading, quality in (
            (None, Quality.MISSING),
            (-1, Quality.INVALID),
            (4096, Quality.INVALID),
            (float("nan"), Quality.INVALID),
            (True, Quality.INVALID),
        ):
            with self.subTest(reading=reading), self.assertLogs(level=logging.WARNING):
                sensor = LightSensor(
                    "station-a",
                    adc=SimpleNamespace(read_raw=lambda _channel: reading),
                )
                observation = sensor.read()[0]
                self.assertIsNone(observation.value)
                self.assertEqual(observation.quality, quality)

    def test_adc_io_error_becomes_missing_with_no_previous_value_reused(self):
        readings = iter([100, OSError("I2C unavailable"), 200])

        def read_raw(_channel):
            value = next(readings)
            if isinstance(value, Exception):
                raise value
            return value

        sensor = LightSensor("station-a", adc=SimpleNamespace(read_raw=read_raw))
        with self.assertLogs(level=logging.ERROR):
            first, failed, later = (sensor.read()[0] for _ in range(3))

        self.assertEqual(first.value, 100)
        self.assertIsNone(failed.value)
        self.assertEqual(failed.quality, Quality.MISSING)
        self.assertEqual(later.value, 200)


class DhtAdapterTests(unittest.TestCase):
    def test_emits_temperature_and_humidity_as_separate_observations(self):
        sensor = DhtSensor("station-b", model="22", pin=16, read_once=lambda: (55.0, 21.5))
        observations = sensor.read()

        self.assertEqual(
            [(item.metric, item.value, item.unit, item.quality) for item in observations],
            [
                ("temperature", 21.5, "C", Quality.EXPERIMENTAL),
                ("humidity", 55.0, "%", Quality.EXPERIMENTAL),
            ],
        )
        self.assertTrue(all(item.station_id == "station-b" for item in observations))

    def test_missing_and_invalid_readings_emit_nulls_without_reusing_values(self):
        readings = iter([(50.0, 20.0), (None, "checksum error"), (101.0, 20.0)])
        sensor = DhtSensor("station-b", read_once=lambda: next(readings))

        valid = sensor.read()
        missing = sensor.read()
        invalid = sensor.read()

        self.assertEqual([item.value for item in valid], [20.0, 50.0])
        self.assertEqual([item.value for item in missing], [None, None])
        self.assertTrue(all(item.quality == Quality.MISSING for item in missing))
        self.assertEqual([item.value for item in invalid], [None, None])
        self.assertTrue(all(item.quality == Quality.INVALID for item in invalid))

    def test_driver_error_emits_missing_observations(self):
        def fail():
            raise OSError("sensor unavailable")

        with self.assertLogs(level=logging.ERROR):
            observations = DhtSensor("station-b", read_once=fail).read()

        self.assertTrue(all(item.value is None for item in observations))
        self.assertTrue(all(item.quality == Quality.MISSING for item in observations))


if __name__ == "__main__":
    unittest.main()
