"""Reads one NatureMatch phone: SELECT, then CONFIRM. Nothing is recorded before CONFIRM."""
from typing import Protocol

from . import protocol
from .iso14443 import IsoDep, Pcd, PcdTimeout, activate
from .protocol import NotNatureMatch, PhoneMessage


class ApduLink(Protocol):
    def apdu(self, command: bytes) -> bytes: ...


def read_phone(link: ApduLink) -> PhoneMessage:
    message = protocol.parse_select_response(link.apdu(protocol.select_apdu()))
    protocol.check_confirm_response(link.apdu(protocol.confirm_apdu(message.session)))
    return message


SELECT_MEANING = {
    protocol.SW_OK: "NatureMatch app answered with a prepared entry/exit",
    protocol.SW_NOTHING_PREPARED: "NatureMatch app answered, but nothing is prepared in the app",
    protocol.SW_AID_NOT_FOUND: "Android: no app for this AID (NatureMatch app not installed?)",
}


def diagnose(pcd: Pcd) -> list[str] | None:
    """Describe one tap step by step, without CONFIRM: nothing is registered.

    Returns None when the field is empty. Never reports the UID itself.
    """
    try:
        target = activate(pcd)
    except PcdTimeout:
        return None
    lines = [f"detected: SAK {target.sak:#04x}, UID {len(target.uid)} bytes"]
    if not target.iso_dep:
        lines.append("not ISO 14443-4: a plain card (MIFARE/NTAG), not a phone")
        return lines
    link = IsoDep(pcd)
    try:
        ats = link.rats()
        lines.append(f"ATS {ats.hex()}, command timeout {link.timeout_ms} ms")
        resp = link.apdu(protocol.select_apdu())
        sw = resp[-2:]
        lines.append(f"SELECT NatureMatch AID -> status {sw.hex()}: "
                     + SELECT_MEANING.get(sw, "unexpected status"))
        if sw == protocol.SW_OK:
            message = protocol.parse_select_response(resp)
            lines.append(f"payload OK: {message.event} / {message.activity} "
                         "(not confirmed: diagnose mode registers nothing)")
    except Exception as error:  # report every failure in diagnose mode
        lines.append(f"failed: {type(error).__name__}: {error}")
    finally:
        link.deselect()
    return lines


class PhoneReader:
    """Polls a PCD (the RFID 2 chip). poll() returns None when the field is empty."""

    def __init__(self, pcd: Pcd):
        self.pcd = pcd

    def poll(self) -> PhoneMessage | None:
        try:
            target = activate(self.pcd)
        except PcdTimeout:
            return None
        if not target.iso_dep:
            raise NotNatureMatch("card without ISO 14443-4 (for example a MIFARE or NTAG card)")
        link = IsoDep(self.pcd)
        link.rats()
        try:
            return read_phone(link)
        finally:
            link.deselect()     # phone goes to HALT: not read again until it leaves the field
