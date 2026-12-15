# Voluntary check-in with the Android app and the RFID 2 reader

## Decision

Visitors register entry and exit voluntarily with the NatureMatch Android app. They tap their
phone on an M5Stack Unit RFID 2 at the entrance. The team decided this on 3 December 2026, and it
replaces the earlier printed-code (QR) and NFC-tag ideas: no QR codes or NFC tags are used.
The phone sends only the event (entry or exit), the activity and a random session code.

Consequences to keep in mind:

- **Android only.** iPhones cannot run this kind of card emulation for normal apps. Phones without
  NFC cannot take part either. Recommendations on the web stay available to everyone.
- **Separate from occupancy.** Check-ins are never added to or subtracted from the people count
  from the ultrasonic sensors, and an anonymous crossing never ends a check-in session.
- **Tap matched with the crossing (10 December 2026, needs team approval).** The API pairs each
  entry or exit tap with the first entrance crossing in the same direction that follows it within
  20 seconds; each crossing is used once. This tells how many of the people the counter saw
  inside registered an activity, and which (`with_activity_inside`,
  `with_activity_by_activity` in `GET /stations/{id}/checkins/summary`). The people estimate
  does not change. A tap with no such crossing stays unmatched (`taps_unmatched`) and the visitor
  is not counted as inside. It **relaxes the AGENTS.md rule** that keeps check-ins and occupancy
  fully apart; update `AGENTS.md` if the team keeps it. Limits: in a group, taps are paired with
  crossings in time order, so a tap can be paired with a companion's crossing; this does not
  change the totals. Checked with simulated taps and crossings only
  (`tests/unit/test_tap_matching.py`), not at a real entrance.
- **Privacy.**
  - The session code is 8 random bytes made for one visit, not a phone or card ID.
  - Android also uses a random radio ID for card emulation, and the station never stores or
    logs it.
  - Since 10 December 2026 the app sends the session code, with the visitor's login token, to
    the API (`POST /me/visits`), which links it to the account to count distinct people. This
    is a privacy scope change that needs team approval; see [accounts](accounts.md). Public
    totals never name anyone, and deleting the account deletes the links.
  - Sessions end with exit or after 4 hours.
- **The web feedback page** (`feedback.html?place=…`) assumed a printed code. It was removed on
  11 December 2026; the web is for desktop use, so check-in stays in the Android app.

## How a tap works

```
Visitor: open app -> choose activity -> "Preparar entrada" (valid for 2 min)
Phone near RFID 2:
  station -> SELECT AID F04E4D43484B
  phone   -> 01 | event | activity | session(8) | 90 00     (69 85 = nothing prepared)
  station -> CONFIRM 80 10 00 00 08 session
  phone   -> 90 00, marks the action done
Station records the event only after CONFIRM succeeds.
```

Event codes: 1 = in, 2 = out.

Activity codes (from `config/activity_profiles.yaml`):

| Code | Activity |
| --- | --- |
| 1 | `quiet_studying` |
| 2 | `socialising` |
| 3 | `exercising` |
| 4 | `picnicking` |
| 5 | `relaxing` |
| 6 | `family_play` |

The protocol is defined twice and must stay in sync:

- [protocol.py](../src/naturematch/station/checkin/protocol.py)
- [Protocol.kt](../android/app/src/main/java/org/naturematch/checkin/Protocol.kt)

Both test suites check the same payload vector.

## Station (Raspberry Pi)

| File | Role |
| --- | --- |
| `station/checkin/protocol.py` | Message format and status words (pure) |
| `station/checkin/iso14443.py` | ISO 14443-A activation and ISO-DEP blocks, CRC_A, WTX, chaining (pure) |
| `station/checkin/ws1850s.py` | RFID 2 chip over I2C (MFRC522-compatible registers); only hardware module |
| `station/checkin/reader.py` | Poll, SELECT, CONFIRM |
| `station/checkin/sessions.py` | Temporary sessions, expiry, restore after restart |
| `station/checkin/simulated.py` | Simulated phones for tests and `--simulate` |
| `station/checkin/display.py` | LCD messages: "Welcome!" on entry, "Goodbye!" on exit |
| `station/actuators/lcd.py` | Grove 16x2 LCD (JHD1802) over I2C |

Events use `CheckinEvent` in `common/models.py`. They are appended to a local JSONL spool
(`data/checkins.jsonl`) and then uploaded to the API (see [Upload to the API](#upload-to-the-api)).

```bash
# Without hardware (simulated phones, writes data/checkins.simulated.jsonl):
python -m naturematch.station.checkin --simulate

# On the Pi, after copying config/station.example.yaml to config/station.yaml
# and setting checkin.enabled: true:
pip install -e ".[pi]"          # includes smbus2
python -m naturematch.station.checkin --config config/station.yaml
```

### Upload to the API

Every recorded event (`in`, `out`, `expired`) is written to the JSONL spool first, then
queued in `data/checkin-outbox.sqlite3`. A background thread (the team's `OutboxSender`)
sends the queue to `POST /checkins` and retries every few seconds while the API cannot be
reached, so taps never wait for the network and nothing is lost while the Pi stays powered.
Events keep their `id`, so a resend is counted by the API as a duplicate, not stored twice.
If the API rejects events permanently (HTTP 4xx other than 408/429, for example a reused id),
they are logged, dropped from the queue and kept in the spool.

The API URL comes from `--api-url`, then `API_URL` in `~/.config/naturematch/station.env`,
then `api_url` in the config. `--no-upload` or `checkin.upload: false` keeps events local.
`--resend-spool` queues every event already in the spool, for example the ones recorded
before uploading existed. `--simulate` uploads only with an explicit `--api-url`, and those
events carry quality `simulated`.

API endpoints (also in Swagger at `/docs`):

| Endpoint | Purpose |
| --- | --- |
| `POST /checkins` | JSON array of `CheckinEvent` from one station. Returns `{"accepted", "duplicates"}`. 409 for a reused id with other content, 422 for invalid events |
| `GET /stations/{station_id}/checkins` | Stored events in timestamp order |

Check-ins are stored in their own InfluxDB measurement (`nm_checkin`, tags `station_id`,
`event`, `activity`, `quality`, `matched`). They are never written as crossings and never
change the occupancy estimate. The session is a random value per visit made by the app, not
a card or device ID. Like the rest of the API, these endpoints have no authentication yet,
so use them only on the isolated test network.

The API writes a `crossing_status` field on each InfluxDB check-in row. It uses the same
one-crossing-per-tap rule as the summary. A tap can be `pending` while the 20-second window is
open, `matched` once an eligible crossing is recorded, or `unmatched` once the window closes
without a match. An expiry record shows `not_applicable`. `quality` still describes the NFC event
and the `matched` tag describes whether an NFC check-out had a corresponding NFC check-in.
See the [Data Explorer query](../README.md#influxdb-data-explorer).

Checked on 10 December 2026 with the API running locally (in-memory storage) and simulated
phones: events were uploaded, listed in order, and a resend stored no duplicates. Not yet
checked with the real reader, the Pi or InfluxDB.

### LCD feedback

If the Grove 16x2 LCD (White on Blue) is connected to a Grove I2C socket, the check-in loop
shows on it:

| Tap | Line 1 (still, centred) | Line 2 (rotates) |
| --- | --- | --- |
| Waiting | `NatureMatch` | `Tap your phone here to check in or out` |
| Entry | `Welcome!` | `Enjoy your visit to the park` |
| Exit (also without a known entry) | `Goodbye!` | `Thanks for your visit - see you soon` |
| Entry again while checked in | `Welcome!` | `You are already checked in` |

Lines longer than 16 characters rotate: the start stays still for 1.5 s, then the text moves
one character every 0.4 s in a loop, slowly enough for the LCD to redraw sharply. Shorter
lines are centred and still. The screen is never cleared between steps, only overwritten, so
it does not flicker. The LCD uses its fixed 5x8 font, so every character has the same size.
Only plain ASCII is sent (other characters show as `?`).

A message stays until it has rotated once and at least `lcd.hold_s` seconds (default 5)
have passed, then the waiting text returns. Expired sessions show nothing, and the screen
never shows the session, activity or anything personal. The LCD shares I2C bus 1 with the
RFID 2 (`0x3E` and `0x28`), and `i2cdetect -y 1` should list both. If the LCD is missing or
a write fails, the loop logs a warning and the check-in keeps working. Use `--no-lcd` or
`lcd.enabled: false` to skip it. `--simulate` logs the LCD text instead. Tested with a
simulated screen only, not yet on the Pi.

### Minimal Pi setup and diagnose mode

The full `.[pi]` extras are not needed for the reader. From the repository folder on the Pi:

```bash
sudo raspi-config nonint do_i2c 0          # enable I2C (or raspi-config menu), then reboot
sudo apt install -y i2c-tools && i2cdetect -y 1   # expect 28 (and 3e with the LCD)
python3 -m venv .venv && . .venv/bin/activate
pip install pydantic pydantic-settings pyyaml smbus2 httpx
cp config/station.example.yaml config/station.yaml   # then set checkin.enabled: true
PYTHONPATH=src python -m naturematch.station.checkin --diagnose   # explains each tap, registers nothing
PYTHONPATH=src python -m naturematch.station.checkin               # real check-in loop
```

In diagnose mode:

| Status | Meaning |
| --- | --- |
| `9000` | The app answered with a prepared entry or exit |
| `6985` | The app answered, but nothing is prepared in it |
| `6a82` | Android found no app for the NatureMatch AID: the app is not installed, or another program sent a different AID |

A "type 4 command rejected (6a82)" message seen on 3 December 2026 came from a different reader program that looks for standard NDEF tags. That program cannot talk to the app; use this one.

### First hardware checks (to do)

1. Enable I2C on the Pi.
2. Connect the RFID 2 to a Grove **I2C** socket of the Base Hat. The team reports that the voltage
   is compatible; record the module revision.
3. `i2cdetect -y 1` should show `28`. Note the value printed for the version register at startup.
4. Tap a MIFARE or NTAG card: the log should say "card or phone without the NatureMatch app".
   This checks activation without the app.
5. Tap an Android phone with the app and an entry prepared. Then repeat with screen locked,
   nothing prepared, and the phone removed early.
6. Record results in `validation/results/`. Keep simulated and physical results apart.

Known risks:

- The WS1850S is assumed to behave like an MFRC522; this is not confirmed.
- Phone answer times may need longer timeouts (WTX is handled).
- Phone cases and the antenna position affect the read range.

## Android app (`android/`)

- Kotlin, minSdk 24. Internet permission (since 10 December 2026) for the API only, over HTTPS:
  `BuildConfig.API_URL` from `naturematch.apiUrl` in `android/local.properties` (git-ignored).
- `CheckinApduService` answers the reader.
- `CheckinStore` keeps the active session and the prepared action.
- `LoginActivity` is the launcher: visitors sign up or log in first, with accounts stored by
  the API ([accounts](accounts.md)). Home and check-in send visitors without a session back to it.
- Each new check-in session is linked to the account on the API (`VisitLinks`,
  `POST /me/visits`), queued while offline, so the API can count distinct people who checked in.
  The reader still receives only the activity and the session code, never the account.
- `HomeActivity` is the main screen after login: the same recommendations page as the web (activity pills,
  must-have switches, top pick, place cards with people, noise, light and temperature readings,
  reasons, unknown and excluded places, data notes). It shows the API's live recommendation
  (`GET /recommendations`, from the latest InfluxDB readings) and the NFC totals
  (`/stations/{id}/checkins/summary`), refreshed every minute. If the API can't be reached,
  tapping the error shows the **simulated demo data**: the web's
  `src/naturematch/web/static/demo/demo-data.json`, bundled unchanged as an asset and ranked like
  `demoAssess()` in `app.js`. Parsing is tested in `RecommendationsTest`.
- `MainActivity` is the check-in screen, opened from the "Got there? Check in." card.
- The app text is in English, worded like the web. The palette in `res/values/colors.xml` copies
  the `:root` colours of `src/naturematch/web/static/style.css`. Keep both in sync when either
  changes.

To build:

1. Open the `android/` folder in Android Studio and let it sync Gradle. Only
   `gradle-wrapper.properties` is included; Android Studio can create the wrapper.
2. Run on a physical phone with NFC. Emulators cannot do NFC card emulation.
3. Unit tests: `ProtocolTest`, `RecommendationsTest`, `AccountsTest`.

The application id `org.naturematch.checkin` is a placeholder. Change it before publishing.
