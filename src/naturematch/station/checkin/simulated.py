"""Simulated phones for tests and `--simulate`. They imitate the Android app at APDU level.

SIMULATED: these do not show that a real phone or the RFID 2 reader works.
"""
import secrets

from . import protocol
from .iso14443 import PcdError


class SimulatedPhone:
    def __init__(self, event: str | None = None, activity: str | None = None,
                 session: str | None = None, has_app: bool = True, leaves_early: bool = False):
        self.event = event
        self.activity = activity
        self.session = session or secrets.token_hex(protocol.SESSION_BYTES)
        self.has_app = has_app
        self.leaves_early = leaves_early     # taken away before CONFIRM
        self.confirmed = False

    def apdu(self, command: bytes) -> bytes:
        if command == protocol.select_apdu():
            if not self.has_app:
                return protocol.SW_AID_NOT_FOUND
            if self.event is None:
                return protocol.SW_NOTHING_PREPARED
            payload = protocol.encode_payload(self.event, self.activity, self.session)
            return payload + protocol.SW_OK
        if command[:2] == bytes([protocol.CONFIRM_CLA, protocol.CONFIRM_INS]):
            if self.leaves_early:
                raise PcdError("phone left the field")
            if self.event is not None and command[5:] == bytes.fromhex(self.session):
                self.confirmed = True
                return protocol.SW_OK
            return protocol.SW_WRONG_DATA
        return protocol.SW_INS_NOT_SUPPORTED


def demo_sequence() -> list[tuple[str, SimulatedPhone]]:
    """A short scripted visit, used by `python -m naturematch.station.checkin --simulate`."""
    visitor = secrets.token_hex(protocol.SESSION_BYTES)
    return [
        ("visitor prepares an entry for relaxing",
         SimulatedPhone("in", "relaxing", visitor)),
        ("same visitor taps again with the entry still prepared",
         SimulatedPhone("in", "relaxing", visitor)),
        ("phone with the app open but nothing prepared", SimulatedPhone()),
        ("phone without the NatureMatch app", SimulatedPhone(has_app=False)),
        ("second visitor moves the phone away too early",
         SimulatedPhone("in", "exercising", leaves_early=True)),
        ("first visitor prepares the exit", SimulatedPhone("out", "relaxing", visitor)),
    ]
