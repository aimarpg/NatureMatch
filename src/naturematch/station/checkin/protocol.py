"""NatureMatch phone check-in protocol, version 1.

Mirror: android/app/src/main/java/org/naturematch/checkin/Protocol.kt (keep both in sync).

The Android app emulates an ISO 14443-4 card (Host Card Emulation) that answers only
NatureMatch's proprietary AID. The station is the reader:

1. SELECT AID -> phone answers PAYLOAD + 90 00, or 69 85 when nothing is prepared.
2. CONFIRM    -> phone marks the prepared action as done and answers 90 00.

The station records the event only after step 2 succeeds, so phone and station agree.

PAYLOAD (11 bytes): version (1) | event (1) | activity (1) | session (8 random bytes)
"""
from dataclasses import dataclass

AID = bytes.fromhex("F04E4D43484B")  # F0 (proprietary) + ASCII "NMCHK"
VERSION = 1
SESSION_BYTES = 8
PAYLOAD_LEN = 3 + SESSION_BYTES

EVENTS = {1: "in", 2: "out"}
EVENT_CODES = {name: code for code, name in EVENTS.items()}

# Wire codes for the ids in config/activity_profiles.yaml.
ACTIVITIES = {
    1: "quiet_studying",
    2: "socialising",
    3: "exercising",
    4: "picnicking",
    5: "relaxing",
    6: "family_play",
}
ACTIVITY_CODES = {name: code for code, name in ACTIVITIES.items()}

CONFIRM_CLA = 0x80
CONFIRM_INS = 0x10

SW_OK = b"\x90\x00"
SW_NOTHING_PREPARED = b"\x69\x85"   # app installed, no check-in/out prepared
SW_AID_NOT_FOUND = b"\x6a\x82"      # Android answers this when no app owns the AID
SW_WRONG_DATA = b"\x6a\x80"
SW_INS_NOT_SUPPORTED = b"\x6d\x00"


class CheckinError(Exception):
    """A phone or card was read, but no check-in/out happened."""


class NotNatureMatch(CheckinError):
    """Card or phone without the NatureMatch app."""


class NothingPrepared(CheckinError):
    """NatureMatch app present, but the visitor has not prepared an entry or exit."""


class BadResponse(CheckinError):
    """Malformed or unexpected answer."""


@dataclass(frozen=True)
class PhoneMessage:
    event: str      # "in" | "out"
    activity: str   # activity id
    session: str    # 16 lowercase hex characters


def select_apdu() -> bytes:
    return bytes([0x00, 0xA4, 0x04, 0x00, len(AID)]) + AID + b"\x00"


def confirm_apdu(session: str) -> bytes:
    raw = bytes.fromhex(session)
    if len(raw) != SESSION_BYTES:
        raise ValueError("session must be 8 bytes")
    return bytes([CONFIRM_CLA, CONFIRM_INS, 0x00, 0x00, len(raw)]) + raw


def encode_payload(event: str, activity: str, session: str) -> bytes:
    raw = bytes.fromhex(session)
    if len(raw) != SESSION_BYTES:
        raise ValueError("session must be 8 bytes")
    return bytes([VERSION, EVENT_CODES[event], ACTIVITY_CODES[activity]]) + raw


def decode_payload(data: bytes) -> PhoneMessage:
    if len(data) != PAYLOAD_LEN:
        raise BadResponse(f"payload length {len(data)}, expected {PAYLOAD_LEN}")
    if data[0] != VERSION:
        raise BadResponse(f"unsupported protocol version {data[0]}")
    if data[1] not in EVENTS:
        raise BadResponse(f"unknown event code {data[1]}")
    if data[2] not in ACTIVITIES:
        raise BadResponse(f"unknown activity code {data[2]}")
    return PhoneMessage(EVENTS[data[1]], ACTIVITIES[data[2]], data[3:].hex())


def parse_select_response(resp: bytes) -> PhoneMessage:
    if len(resp) < 2:
        raise BadResponse("response too short")
    data, sw = resp[:-2], resp[-2:]
    if sw == SW_AID_NOT_FOUND:
        raise NotNatureMatch("no NatureMatch app answered")
    if sw == SW_NOTHING_PREPARED:
        raise NothingPrepared("app open, but no entry or exit prepared")
    if sw != SW_OK:
        raise BadResponse(f"status {sw.hex()}")
    return decode_payload(data)


def check_confirm_response(resp: bytes) -> None:
    if resp != SW_OK:
        raise BadResponse(f"confirm refused: {resp.hex() or 'empty'}")
