"""M5Stack Unit RFID 2 (WS1850S, MFRC522-compatible registers) over I2C. Hardware only.

NOT VERIFIED ON HARDWARE. Register map and init sequence follow the MFRC522 datasheet,
which the WS1850S is reported to share. Default I2C address 0x28 on bus 1 (Grove I2C
socket of the Base Hat). Check `i2cdetect -y 1` first; see docs/checkin.md.
"""
import time

from .iso14443 import PcdError, PcdTimeout

# Registers
COMMAND = 0x01
COM_IRQ = 0x04
ERROR = 0x06
FIFO_DATA = 0x09
FIFO_LEVEL = 0x0A
CONTROL = 0x0C
BIT_FRAMING = 0x0D
MODE = 0x11
TX_MODE = 0x12
RX_MODE = 0x13
TX_CONTROL = 0x14
TX_ASK = 0x15
MOD_WIDTH = 0x24
T_MODE = 0x2A
T_PRESCALER = 0x2B
T_RELOAD_H = 0x2C
T_RELOAD_L = 0x2D
VERSION = 0x37

# Commands
IDLE = 0x00
TRANSCEIVE = 0x0C
SOFT_RESET = 0x0F

FIFO_SIZE = 64
TIMER_TICKS_PER_MS = 40      # prescaler 0xA9 -> 13.56 MHz / 339 = 40 kHz


class WS1850S:
    def __init__(self, bus: int = 1, address: int = 0x28, smbus=None):
        if smbus is None:
            from smbus2 import SMBus  # optional dependency: pip install -e ".[pi]"
            smbus = SMBus(bus)
        self.i2c = smbus
        self.address = address
        self.reset()

    def _w(self, reg: int, value: int) -> None:
        self.i2c.write_byte_data(self.address, reg, value & 0xFF)

    def _r(self, reg: int) -> int:
        return self.i2c.read_byte_data(self.address, reg)

    def _set_bits(self, reg: int, mask: int) -> None:
        self._w(reg, self._r(reg) | mask)

    def _clear_bits(self, reg: int, mask: int) -> None:
        self._w(reg, self._r(reg) & ~mask)

    def version(self) -> int:
        return self._r(VERSION)

    def reset(self) -> None:
        self._w(COMMAND, SOFT_RESET)
        deadline = time.monotonic() + 0.1
        while self._r(COMMAND) & 0x10 and time.monotonic() < deadline:   # PowerDown bit
            time.sleep(0.005)
        self._w(TX_MODE, 0x00)        # 106 kbps, hardware CRC off (done in software)
        self._w(RX_MODE, 0x00)
        self._w(MOD_WIDTH, 0x26)
        self._w(T_MODE, 0x80)         # timer starts automatically after transmission
        self._w(T_PRESCALER, 0xA9)
        self._set_timeout(25)
        self._w(TX_ASK, 0x40)         # 100 % ASK modulation
        self._w(MODE, 0x3D)           # CRC preset 0x6363
        self.antenna_on()

    def antenna_on(self) -> None:
        if self._r(TX_CONTROL) & 0x03 != 0x03:
            self._set_bits(TX_CONTROL, 0x03)

    def antenna_off(self) -> None:
        self._clear_bits(TX_CONTROL, 0x03)

    def reset_field(self, off_s: float = 0.1) -> None:
        """Switch the RF field off and on, which resets any phone or card in it."""
        self.antenna_off()
        time.sleep(off_s)
        self.antenna_on()

    def _set_timeout(self, timeout_ms: int) -> None:
        ticks = max(1, min(0xFFFF, int(timeout_ms * TIMER_TICKS_PER_MS)))
        self._w(T_RELOAD_H, ticks >> 8)
        self._w(T_RELOAD_L, ticks & 0xFF)

    def transceive(self, data: bytes, *, valid_bits: int = 0, timeout_ms: int = 25) -> bytes:
        if len(data) > FIFO_SIZE:
            raise ValueError("frame larger than the chip FIFO")
        self._set_timeout(timeout_ms)
        self._w(COMMAND, IDLE)
        self._w(COM_IRQ, 0x7F)                 # clear interrupt flags
        self._w(FIFO_LEVEL, 0x80)              # flush FIFO
        for byte in data:
            self._w(FIFO_DATA, byte)
        self._w(BIT_FRAMING, valid_bits & 0x07)
        self._w(COMMAND, TRANSCEIVE)
        self._set_bits(BIT_FRAMING, 0x80)      # StartSend
        deadline = time.monotonic() + timeout_ms / 1000 + 0.05
        try:
            while True:
                irq = self._r(COM_IRQ)
                if irq & 0x30:                 # RxIRq or IdleIRq: frame received
                    break
                if irq & 0x01 or time.monotonic() > deadline:   # TimerIRq
                    raise PcdTimeout("no answer")
        finally:
            self._clear_bits(BIT_FRAMING, 0x80)
        error = self._r(ERROR)
        if error & 0x08:
            raise PcdError("collision: more than one card or phone")
        if error & 0x13:                       # BufferOvfl, ParityErr, ProtocolErr
            raise PcdError(f"error register {error:#04x}")
        count = self._r(FIFO_LEVEL) & 0x7F
        return bytes(self._r(FIFO_DATA) for _ in range(count))
