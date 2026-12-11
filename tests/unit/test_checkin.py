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


# ---------- LCD feedback (fake screen and clock: no hardware) ----------

class FakeScreen:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.shown: list[tuple[str, str]] = []
        self.closed = False

    def write(self, line1, line2=""):
        if self.fail:
            raise OSError("I2C write failed")
        self.shown.append((line1, line2))

    def close(self):
        self.closed = True


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make_station(tmp_path, screen=None, clock=None):
    from naturematch.station.checkin.__main__ import Station
    from naturematch.station.checkin.display import CheckinDisplay

    screen = screen or FakeScreen()
    display = CheckinDisplay(screen, hold_s=5, clock=clock or FakeClock())
    return Station(SessionTracker("NM-01"), tmp_path / "checkins.jsonl", display), screen


def test_lcd_welcome_on_entry_goodbye_on_exit_then_idle(tmp_path):
    from naturematch.station.checkin import display as d

    clock = FakeClock()
    station, screen = make_station(tmp_path, clock=clock)
    assert station.display.lines == d.IDLE
    station.record(msg("in"))
    assert station.display.lines == d.WELCOME
    assert screen.shown[-1][0] == "    Welcome!    "
    clock.now += d.rotation_s(d.WELCOME) - 0.1
    station.refresh_display()
    assert station.display.lines == d.WELCOME
    clock.now += 0.2
    station.refresh_display()
    assert station.display.lines == d.IDLE
    station.record(msg("out"))
    assert station.display.lines == d.GOODBYE
    assert screen.shown[-1][0] == "    Goodbye!    "
    assert (tmp_path / "checkins.jsonl").read_text().count("\n") == 2


def test_lcd_message_stays_at_least_hold_s(tmp_path):
    from naturematch.station.checkin import display as d

    clock = FakeClock()
    station, _ = make_station(tmp_path, clock=clock)
    station.display.hold_s = 60
    station.record(msg("in"))
    clock.now += 59
    station.refresh_display()
    assert station.display.lines == d.WELCOME


def test_lcd_long_lines_rotate_and_short_lines_stay_centred():
    from naturematch.station.checkin.display import GAP, PAUSE_S, STEP_S, CheckinDisplay, frame

    text = "Enjoy your visit to the park"
    assert frame(text, 0) == "Enjoy your visit"
    assert frame(text, 1) == "njoy your visit "
    assert frame(text, len(text) + len(GAP)) == frame(text, 0)          # full loop
    assert frame(text, len(text)) == GAP + "Enjoy your vi"               # start comes round
    assert frame("Goodbye!", 7) == "    Goodbye!    "

    clock = FakeClock()
    screen = FakeScreen()
    display = CheckinDisplay(screen, clock=clock)
    first = list(screen.shown)
    clock.now += PAUSE_S - 0.1
    display.tick()
    assert screen.shown == first                     # start held still, nothing rewritten
    clock.now += 0.2
    display.tick()
    assert screen.shown[-1][1] == frame(display.lines[1], 1)
    writes = len(screen.shown)
    display.tick()
    assert len(screen.shown) == writes               # same frame: no rewrite, no flicker
    clock.now += STEP_S
    display.tick()
    assert screen.shown[-1][1] == frame(display.lines[1], 2)
    assert all(len(a) == len(b) == 16 for a, b in screen.shown)


def test_lcd_repeated_entry_and_unmatched_exit(tmp_path):
    from naturematch.station.checkin import display as d

    station, _ = make_station(tmp_path)
    station.record(msg("out"))          # no known entry here: the visitor is still leaving
    assert station.display.lines == d.GOODBYE
    station.record(msg("in"))
    station.record(msg("in"))
    assert station.display.lines == d.ALREADY_IN


def test_lcd_shows_nothing_for_expired_sessions():
    from naturematch.common.models import CheckinEvent
    from naturematch.station.checkin.display import IDLE, CheckinDisplay

    display = CheckinDisplay(FakeScreen(), clock=FakeClock())
    display.event(CheckinEvent(station_id="NM-01", session=SESSION, activity="relaxing",
                               event="expired"))
    assert display.lines == IDLE


def test_failing_lcd_never_stops_checkins(tmp_path):
    station, _ = make_station(tmp_path, screen=FakeScreen(fail=True))
    station.record(msg("in"))
    station.record(msg("out"))
    station.refresh_display()
    assert (tmp_path / "checkins.jsonl").read_text().count("\n") == 2


def test_lcd_text_is_plain_ascii():
    from naturematch.station.actuators.lcd import fit
    from naturematch.station.checkin import display as d

    for line in (*d.IDLE, *d.WELCOME, *d.GOODBYE, *d.ALREADY_IN):
        assert line.isascii() and line.isprintable()
    for title in (d.IDLE[0], d.WELCOME[0], d.GOODBYE[0], d.ALREADY_IN[0]):
        assert len(title) <= 16          # titles stay still and centred
    assert fit("Adiós") == "Adi?s".ljust(16)
    assert fit("x" * 20) == "x" * 16
