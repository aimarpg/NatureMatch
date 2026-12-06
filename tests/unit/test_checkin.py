"""Check-in protocol, ISO-DEP framing and sessions. Simulated phones only: no hardware."""
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from naturematch.station.checkin import protocol
from naturematch.station.checkin.iso14443 import (
    IsoDep,
    PcdError,
    PcdTimeout,
    activate,
    crc_a,
    strip_crc,
    with_crc,
)
from naturematch.station.checkin.protocol import (
    BadResponse,
    NothingPrepared,
    NotNatureMatch,
    PhoneMessage,
)
from naturematch.station.checkin.reader import PhoneReader, diagnose, read_phone
from naturematch.station.checkin.sessions import SessionTracker
from naturematch.station.checkin.simulated import SimulatedPhone
from naturematch.station.counter.occupancy import Occupancy

SESSION = "0011223344556677"
T0 = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


# ---------- protocol ----------

def test_payload_vector_shared_with_android():
    # Same vector as ProtocolTest.kt: keeps Python and Kotlin in sync.
    assert protocol.encode_payload("in", "relaxing", SESSION).hex() == "0101050011223344556677"
    assert protocol.select_apdu().hex() == "00a4040006f04e4d43484b00"
    assert protocol.confirm_apdu(SESSION).hex() == "80100000080011223344556677"


def test_activity_codes_match_profiles():
    profiles_path = Path(__file__).parents[2] / "config" / "activity_profiles.yaml"
    profiles = yaml.safe_load(profiles_path.read_text())
    assert set(protocol.ACTIVITY_CODES) == set(profiles)


@pytest.mark.parametrize("sw, error", [
    (protocol.SW_AID_NOT_FOUND, NotNatureMatch),
    (protocol.SW_NOTHING_PREPARED, NothingPrepared),
    (b"\x6f\x00", BadResponse),
])
def test_select_status_words(sw, error):
    with pytest.raises(error):
        protocol.parse_select_response(sw)


@pytest.mark.parametrize("payload", [
    "0101050011223344",          # too short
    "0201050011223344556677",    # unknown version
    "0103050011223344556677",    # unknown event
    "0101090011223344556677",    # unknown activity
])
def test_bad_payloads(payload):
    with pytest.raises(BadResponse):
        protocol.parse_select_response(bytes.fromhex(payload) + protocol.SW_OK)


# ---------- reader with simulated phones ----------

def test_read_phone_confirms():
    phone = SimulatedPhone("in", "relaxing", SESSION)
    assert read_phone(phone) == PhoneMessage("in", "relaxing", SESSION)
    assert phone.confirmed


def test_phone_leaving_before_confirm_is_not_read():
    phone = SimulatedPhone("in", "relaxing", SESSION, leaves_early=True)
    with pytest.raises(PcdError):
        read_phone(phone)
    assert not phone.confirmed


def test_nothing_prepared_and_no_app():
    with pytest.raises(NothingPrepared):
        read_phone(SimulatedPhone())
    with pytest.raises(NotNatureMatch):
        read_phone(SimulatedPhone(has_app=False))


# ---------- ISO 14443 framing ----------

def test_crc_a_known_vectors():
    assert crc_a(b"\x50\x00") == bytes.fromhex("57cd")   # HLTA
    assert crc_a(b"\xe0\x50") == bytes.fromhex("bca5")   # RATS, FSDI 5
    assert strip_crc(with_crc(b"\x01\x02")) == b"\x01\x02"
    with pytest.raises(PcdError):
        strip_crc(b"\x01\x02\x00\x00")


class FakeCard:
    """Frame-level ISO 14443-A target wrapping a simulated phone (the PCD's view)."""

    UID = bytes.fromhex("08a1b2c3")   # Android HCE style random UID

    def __init__(self, phone, sak=0x20, wtx=False, chain=False, present=True):
        self.phone, self.sak, self.wtx, self.chain, self.present = phone, sak, wtx, chain, present
        self.pending = None
        self.rest = None

    def transceive(self, data, *, valid_bits=0, timeout_ms=25):
        if not self.present:
            raise PcdTimeout("empty field")
        if data == b"\x26" and valid_bits == 7:
            return b"\x04\x00"
        if data == b"\x93\x20":
            bcc = self.UID[0] ^ self.UID[1] ^ self.UID[2] ^ self.UID[3]
            return self.UID + bytes([bcc])
        frame = strip_crc(data)
        if frame[:2] == b"\x93\x70":
            return with_crc(bytes([self.sak]))
        if frame[0] == 0xE0:
            return with_crc(bytes.fromhex("0578807002"))   # FWI 7
        pcb = frame[0]
        if pcb == 0xC2:
            return with_crc(b"\xc2")
        if pcb & 0xF7 == 0xF2:                              # WTX answered: now reply
            return self._reply(*self.pending)
        if pcb & 0xE6 == 0xA2:                              # R(ACK): send the rest
            rest, self.rest = self.rest, None
            return with_crc(bytes([0x02 | (pcb & 1)]) + rest)
        if pcb & 0xE2 == 0x02:
            answer = self.phone.apdu(frame[1:])
            if self.wtx:
                self.wtx = False
                self.pending = (pcb & 1, answer)
                return with_crc(b"\xf2\x01")
            return self._reply(pcb & 1, answer)
        raise AssertionError(f"unexpected frame {frame.hex()}")

    def _reply(self, block, answer):
        if self.chain and len(answer) > 4:
            self.chain = False
            self.rest = answer[4:]
            return with_crc(bytes([0x12 | block]) + answer[:4])
        return with_crc(bytes([0x02 | block]) + answer)


@pytest.mark.parametrize("wtx, chain", [(False, False), (True, False), (False, True), (True, True)])
def test_phone_reader_over_iso_dep(wtx, chain):
    phone = SimulatedPhone("out", "exercising", SESSION)
    reader = PhoneReader(FakeCard(phone, wtx=wtx, chain=chain))
    assert reader.poll() == PhoneMessage("out", "exercising", SESSION)
    assert phone.confirmed


def test_empty_field_and_plain_card():
    assert PhoneReader(FakeCard(None, present=False)).poll() is None
    with pytest.raises(NotNatureMatch):
        PhoneReader(FakeCard(None, sak=0x08)).poll()      # MIFARE Classic style SAK


def test_activate_and_ats_timeout():
    card = FakeCard(SimulatedPhone())
    assert activate(card).iso_dep
    link = IsoDep(card)
    link.rats()
    assert link.timeout_ms == 300   # FWI 7 is ~39 ms, but Android may start the service slowly


def test_diagnose_explains_each_case_without_confirming():
    assert diagnose(FakeCard(None, present=False)) is None
    assert "plain card" in diagnose(FakeCard(None, sak=0x08))[-1]
    assert "6a82" in diagnose(FakeCard(SimulatedPhone(has_app=False)))[-1]
    assert "6985" in diagnose(FakeCard(SimulatedPhone()))[-1]
    phone = SimulatedPhone("in", "picnicking", SESSION)
    lines = diagnose(FakeCard(phone))
    assert "payload OK: in / picnicking" in lines[-1]
    assert not phone.confirmed
    assert not any(SESSION in line or "a1b2c3" in line for line in lines)  # no IDs printed


# ---------- sessions ----------

def msg(event, activity="relaxing", session=SESSION):
    return PhoneMessage(event, activity, session)


def test_entry_then_exit():
    t = SessionTracker("NM-01")
    entry = t.handle(msg("in"), T0)
    assert (entry.event, entry.activity, entry.matched) == ("in", "relaxing", True)
    assert t.active_counts() == {"relaxing": 1}
    leave = t.handle(msg("out"), T0 + timedelta(minutes=30))
    assert (leave.event, leave.matched) == ("out", True)
    assert t.active_counts() == {}


def test_repeated_entry_is_ignored():
    t = SessionTracker("NM-01")
    t.handle(msg("in"), T0)
    assert t.handle(msg("in"), T0 + timedelta(seconds=3)) is None
    assert t.active_counts() == {"relaxing": 1}


def test_unmatched_exit_is_recorded_as_unmatched():
    event = SessionTracker("NM-01").handle(msg("out"), T0)
    assert (event.event, event.matched) == ("out", False)


def test_sessions_expire():
    t = SessionTracker("NM-01", expiry=timedelta(hours=4))
    t.handle(msg("in"), T0)
    assert t.expire(T0 + timedelta(hours=3)) == []
    [expired] = t.expire(T0 + timedelta(hours=4))
    assert expired.event == "expired"
    assert t.active_counts() == {}


def test_restore_after_restart():
    first = SessionTracker("NM-01")
    events = [first.handle(msg("in", session="aa" * 8), T0),
              first.handle(msg("in", "exercising", "bb" * 8), T0),
              first.handle(msg("out", session="aa" * 8), T0 + timedelta(minutes=5))]
    second = SessionTracker("NM-01")
    second.restore(events)
    assert second.active_counts() == {"exercising": 1}


def test_checkins_never_touch_occupancy():
    occupancy = Occupancy(10)
    t = SessionTracker("NM-01")
    t.handle(msg("in"), T0)
    t.handle(msg("out"), T0 + timedelta(minutes=1))
    assert occupancy.count == 10
    assert not hasattr(t, "occupancy")
