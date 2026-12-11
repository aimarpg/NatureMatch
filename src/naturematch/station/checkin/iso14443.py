"""ISO 14443-A activation and ISO 14443-4 (ISO-DEP) block exchange over a raw PCD.

Pure framing logic: the chip driver (ws1850s.py) only sends and receives raw frames.
CRC_A is added and checked here in software, so the chip's hardware CRC stays off.
Simplifications for a phone that sends short answers: one target at a time (collisions
are treated as errors), no CID/NAD, no transmit chaining (commands must fit one frame).
"""
from dataclasses import dataclass
from typing import Protocol

FSDI = 4            # reader frame size 48 bytes: fits the chip's 64-byte FIFO
FSD = 48
MIN_TIMEOUT_MS = 20
# Android may need a few hundred ms to start the app's service on the first command.
APDU_MIN_TIMEOUT_MS = 300
MAX_TIMEOUT_MS = 1600    # the chip timer cannot count much longer at 40 kHz


class PcdError(Exception):
    """Transmission error, collision, CRC failure or protocol violation."""


class PcdTimeout(PcdError):
    """No answer before the timeout (usually: nothing in the field)."""


class Pcd(Protocol):
    def transceive(self, data: bytes, *, valid_bits: int = 0, timeout_ms: int = 25) -> bytes:
        """Send a raw frame and return the answer. valid_bits: bits in last byte (0 = 8)."""
        ...


def crc_a(data: bytes) -> bytes:
    crc = 0x6363
    for byte in data:
        ch = (byte ^ crc) & 0xFF
        ch = (ch ^ (ch << 4)) & 0xFF
        crc = ((crc >> 8) ^ (ch << 8) ^ (ch << 3) ^ (ch >> 4)) & 0xFFFF
    return bytes([crc & 0xFF, crc >> 8])


def with_crc(frame: bytes) -> bytes:
    return frame + crc_a(frame)


def strip_crc(frame: bytes) -> bytes:
    if len(frame) < 3 or crc_a(frame[:-2]) != frame[-2:]:
        raise PcdError("CRC_A check failed")
    return frame[:-2]


@dataclass(frozen=True)
class Target:
    uid: bytes   # never logged or stored: Android phones use a random UID anyway
    sak: int

    @property
    def iso_dep(self) -> bool:
        return bool(self.sak & 0x20)


def activate(pcd: Pcd) -> Target:
    """REQA + anticollision + SELECT. Raises PcdTimeout when the field is empty."""
    atqa = pcd.transceive(b"\x26", valid_bits=7)
    if len(atqa) != 2:
        raise PcdError("bad ATQA")
    uid = b""
    for sel in (0x93, 0x95, 0x97):
        resp = pcd.transceive(bytes([sel, 0x20]))
        if len(resp) != 5 or resp[4] != resp[0] ^ resp[1] ^ resp[2] ^ resp[3]:
            raise PcdError("anticollision failed")
        sak_bytes = strip_crc(pcd.transceive(with_crc(bytes([sel, 0x70]) + resp)))
        if len(sak_bytes) != 1:
            raise PcdError("bad SAK")
        sak = sak_bytes[0]
        uid += resp[1:4] if resp[0] == 0x88 else resp[0:4]
        if not sak & 0x04:          # UID complete
            return Target(uid, sak)
    raise PcdError("UID longer than three cascade levels")


def fwt_ms(fwi: int) -> float:
    """Frame waiting time: (256 * 16 / fc) * 2^FWI."""
    return 256 * 16 / 13.56e6 * (2 ** fwi) * 1000


class IsoDep:
    """ISO 14443-4 half-duplex block protocol. Use: rats(), apdu(...), deselect()."""

    def __init__(self, pcd: Pcd):
        self.pcd = pcd
        self.block = 0
        self.timeout_ms = 100

    def rats(self) -> bytes:
        ats = strip_crc(self.pcd.transceive(with_crc(bytes([0xE0, FSDI << 4])), timeout_ms=100))
        if not ats or ats[0] != len(ats):
            raise PcdError("bad ATS")
        fwi = 4
        if len(ats) > 1:
            t0 = ats[1]
            idx = 2 + (1 if t0 & 0x10 else 0)          # skip TA
            if t0 & 0x20 and idx < len(ats):           # TB holds FWI
                fwi = ats[idx] >> 4
        if fwi > 14:
            fwi = 4
        self.timeout_ms = int(min(MAX_TIMEOUT_MS, max(APDU_MIN_TIMEOUT_MS, 2 * fwt_ms(fwi) + 10)))
        self.block = 0
        return ats

    def _send(self, frame: bytes, timeout_ms: int | None = None) -> bytes:
        timeout = timeout_ms or self.timeout_ms
        resp = strip_crc(self.pcd.transceive(with_crc(frame), timeout_ms=timeout))
        if not resp:
            raise PcdError("empty block")
        return resp

    def apdu(self, command: bytes) -> bytes:
        if len(command) + 3 > FSD:
            raise ValueError("command too long for one frame")
        resp = self._send(bytes([0x02 | self.block]) + command)
        answer = b""
        for _ in range(64):                            # bound WTX/chaining loops
            pcb = resp[0]
            if pcb & 0xF7 == 0xF2:                     # S(WTX): card needs more time
                wtxm = resp[1] & 0x3F if len(resp) > 1 else 1
                timeout = min(MAX_TIMEOUT_MS, self.timeout_ms * max(1, wtxm))
                resp = self._send(bytes([0xF2, wtxm]), timeout)
                continue
            if pcb & 0xE2 == 0x02:                     # I-block
                if pcb & 0x01 != self.block:
                    raise PcdError("unexpected block number")
                self.block ^= 1
                answer += resp[1:]
                if pcb & 0x10:                         # card is chaining: ask for more
                    resp = self._send(bytes([0xA2 | self.block]))
                    continue
                return answer
            raise PcdError(f"unexpected PCB {pcb:#04x}")
        raise PcdError("too many WTX/chained blocks")

    def deselect(self) -> None:
        try:
            self._send(b"\xc2", MIN_TIMEOUT_MS)
        except PcdError:
            pass
