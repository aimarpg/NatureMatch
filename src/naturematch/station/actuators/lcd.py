"""Grove 16x2 LCD (White on Blue, JHD1802 controller) on I2C.

Same command framing as the team's LCD diagnostic (Seeed grove.py reference). The
controller has no read-back: a successful write means the I2C bus accepted the bytes,
not that the text is visible. Wiring: any Grove I2C socket, 3.3 V, address 0x3E on bus 1
(docs/hardware/pin-inventory.md on the sensor branches).
"""
import logging
import time

ROWS, COLUMNS = 2, 16
DEFAULT_BUS, DEFAULT_ADDRESS = 1, 0x3E
_COMMAND, _CHARACTER = 0x80, 0x40
_ROW_STARTS = (0x80, 0xC0)

log = logging.getLogger("naturematch.lcd")


def fit(text: str) -> str:
    """16 printable ASCII characters: others become '?', longer text is cut, shorter is padded
    so older characters are overwritten."""
    safe = "".join(c if " " <= c <= "~" else "?" for c in text)
    return safe[:COLUMNS].ljust(COLUMNS)


class Lcd:
    """Writes two lines. Raises OSError when the I2C write fails."""

    def __init__(self, bus: int = DEFAULT_BUS, address: int = DEFAULT_ADDRESS):
        from smbus2 import SMBus

        self.address = address
        self._bus = SMBus(bus)
        try:
            self._command(0x02)        # return home
            time.sleep(0.1)
            self._command(0x28)        # two lines, 5x8 dots: every character the same size
            self._command(0x0C)        # display on, cursor off
            self._command(0x01)        # clear
            time.sleep(0.002)
            self._command(0x06)        # advance cursor after each character
        except OSError:
            self._bus.close()
            raise

    def _command(self, value: int) -> None:
        self._bus.write_byte_data(self.address, _COMMAND, value)

    def write(self, line1: str, line2: str = "") -> None:
        for row_start, line in zip(_ROW_STARTS, (line1, line2), strict=True):
            self._command(row_start)
            for char in fit(line):
                self._bus.write_byte_data(self.address, _CHARACTER, ord(char))

    def close(self) -> None:
        self._bus.close()


class LogLcd:
    """Stand-in for --simulate and tests: logs the text instead of driving hardware."""

    def __init__(self):
        self.lines: tuple[str, str] | None = None

    def write(self, line1: str, line2: str = "") -> None:
        self.lines = (fit(line1).rstrip(), fit(line2).rstrip())
        log.info("LCD (simulated): %s | %s", *self.lines)

    def close(self) -> None:
        pass
