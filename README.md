# NatureMatch
IoT station (Raspberry Pi 5) + API + activity assessment + Grafana. See `docs/`.

## Layout
- `src/naturematch/station`    sensors, entrance counting and local feedback (Pi scaffold)
- `src/naturematch/common`     shared data model (Observation, Quality, units)
- `src/naturematch/service`    HTTP/JSON API and InfluxDB storage
- `src/naturematch/assessment` activity profiles, access filtering and recommendation scoring
- `src/naturematch/web`        static web UI (plain HTML/CSS/JS, no build step), served by the API (`/index.html`; `/` is the API's Swagger page)
- `deploy/`                    systemd units and Docker Compose for the API, Grafana and optional local InfluxDB

See the [local Docker Compose setup](docs/installation.md#local-api-and-influxdb-on-docker-desktop)
to start the API and Grafana against the configured InfluxDB and view station readings.

## Visitor web UI (status 10 December 2026)

`index.html` ranks places for six activities after checking must-haves (step-free route, tables, benches). The API has no surveyed access data yet, so in live mode every must-have starts off, and switching one on lists places under "Not known yet" instead of guessing. `feedback.html?place=<id>` was written for a printed entrance code, which the team dropped on 3 December 2026; its endpoint (`POST /api/v1/feedback`, [proposed contract](docs/api/README.md)) is not implemented and its future needs a decision. The web is served by the API: start it (see below) and open `/index.html`.

Since 10 December 2026 the web (`index.html`) and the Android app show **live recommendations from the API** (`GET /recommendations`, scored from the latest InfluxDB readings) with the readings behind them, and the voluntary NFC totals per station, kept apart from the people estimate. Light and noise are shown as raw sensor levels (ADC counts), not lux or dB. Only quiet study and socialising are scored; the other four activities show "not available yet". `?demo=1` (web) or tapping the error message (app) shows the labelled simulated demo. Checked against a local API with simulated readings; not yet with the Pi's InfluxDB data, and the app has not been run on a device.

## Visitor accounts (status 10 December 2026)

Visitors sign up (name, email, password) and log in before they see recommendations, on the web (`login.html`) and in the Android app (`LoginActivity`). Since 10 December 2026 accounts are **stored by the API in SQLite** (`/auth/*` endpoints, password hashed on the server; clients keep only a token), and the app **links each NFC check-in session to the account** so the API can count distinct people who checked in (`GET /stations/{id}/checkins/summary`, totals only). Both change the proposal's account-free, anonymous design and need team approval. The app's API address is set at build time in `android/local.properties` (`naturematch.apiUrl`, HTTPS, e.g. Tailscale Serve). Plain HTTP only on the isolated test network. See [accounts](docs/accounts.md).

## Voluntary check-in (status 3 December 2026)

Visitors can register entry and exit with their activity using the NatureMatch Android app (`android/`). They tap the phone on an M5Stack RFID 2 reader at the entrance. The reader code is in `src/naturematch/station/checkin/` (`python -m naturematch.station.checkin --simulate` runs without hardware). It is written but not tested with a real phone or reader, and the app has not been compiled yet. It works on Android only, and check-ins are kept separate from the people count. Since 10 December 2026 the reader uploads events to the API (`POST /checkins`, `GET /stations/{id}/checkins`) through a retrying local queue; checked with simulated phones and a local API only. The API also pairs each tap with the entrance crossing that follows it within 20 s, to show what the counted people inside are doing without changing the people estimate (needs team approval; simulated data only). See [check-in](docs/checkin.md).

## Starting Sprint 1

Follow the [Sprint 1 task guide](docs/scrum/sprint-1.md) for the setup tasks, sensor tests and starting order. The existing scaffold and its commands need to be checked in [#47](https://github.com/aimarpg/NatureMatch/issues/47) before they are presented as verified installation instructions.

**Hardware update (19 November 2026)** The available counting hardware is two ultrasonic distance sensors, replacing the proposal's infrared pairs. A Grove 16x2 LCD (White on Blue) replaces the proposal's LED bar for local feedback. The reported inventory also includes light, temperature/humidity, sound and an optional NFC reader. Availability of the activity selector is unconfirmed. See the [wiring and pin inventory](docs/hardware/pin-inventory.md) for socket reservations and compatibility checks. The original proposal and planning documents retain their infrared and LED bar designs.

# Project description

**IoT for reconnecting with nature** · IoT Challenge 2026–27

NatureMatch is a proposed Internet of Things system to help people choose nearby green spaces that suit their intended activity, available time, preferences and access needs. Connected monitoring stations would measure visitor movements and environmental conditions, while a web application would turn those measurements into explained recommendations for studying, running, relaxing or meeting others outdoors.

**Project status: prototype software.** The environmental station runner queues
observations in SQLite and sends them to the API. In Docker Compose the API
stores observations and confirmed crossings in InfluxDB; Grafana is provisioned
with a station operations dashboard. The API can rank registered places for
quiet studying or socialising from their latest readings. Accessibility is
currently unknown. The API-to-InfluxDB-to-Grafana path has been checked using
clearly labelled demo records. The software tests use simulated readings or
mocked hardware. Physical operation of the full pipeline, manual count
validation and sensor calibration still require validation. This README
summarizes the [project proposal](Documents/IoTChallenge.pdf).

## Purpose and intended users

Knowing where a park is does not tell someone whether its current conditions suit their plans. NatureMatch aims to reduce that uncertainty so students, university staff and citizens can make nearby nature part of everyday life. The initial setting is campus gardens and green spaces in Bilbao, with a longer-term vision of supporting additional parks and institutions.

The proposed service has two audiences:

- **Visitors:** a browser-based application to find suitable places, understand the reasons for a recommendation and then put the screen away.
- **University and park managers:** a separate dashboard to inspect aggregate visitor estimates, environmental measurements and historical trends.

For example, a student with a break between classes could look for a quiet place to study within a short journey, requiring step-free access and tables. NatureMatch would first check recorded access and facility information, then rank suitable places using available measurements. It would explain the result, show when readings were taken and clarify that the presence of tables does not guarantee a free table.

## What the system would do

### Estimate occupancy

Two ultrasonic sensors monitor successive zones at an entrance. The Raspberry Pi uses the order in which the zones become occupied and clear again to estimate entries and exits from a known initial count.

This estimate must be validated against manual observations. Occupancy for an entire area requires coverage of every entrance; the initial field test is limited to one entrance in a controlled setting. Missed crossings or interruptions in sensing would require reconciliation of the count.

### Measure local conditions

The environmental station collects temperature, humidity, sound and light readings. Records include timestamps, units and quality information. Occupancy and noise remain separate measurements. UV and gas sensing are optional extensions.

The exact modules and their calibration will determine which claims are possible. The proposed Grove gas sensor provides a qualitative response, not pollutant concentrations or an official Air Quality Index. The UV sensor provides an approximate indicator, not an official UV Index. Noise readings need calibration before being presented as reliable decibel values.

### Recommend places by activity and access needs

The recommendation process would first check essential requirements, such as step-free access, path surfaces and rest facilities, against surveyed place information. It would then rank compatible places with activity-specific preferences: quiet studying, for example, would place different weight on noise and busyness than socializing.

Recommendations would explain their reasons and data limitations. Unknown access characteristics would need to remain explicit rather than being presented as verified suitability. Public weather, environmental and place data could complement station readings, with Euskalmet, Open Data Euskadi and Bilbao Open Data identified in the proposal as potential sources.

### Support optional activity check-ins

If time permits, an NFC reader and activity selector would allow visitors to register their intended activity voluntarily. Temporary sessions would end through check-out or expiry.

**Estimated visitors and active voluntary check-ins are different quantities.** Check-ins would never be added to the occupancy estimate. An anonymous exit cannot identify which activity session to close, and participation does not represent everyone at the location.

## Initial scope

The course minimum viable product (MVP) would demonstrate a complete sensing, analysis and feedback cycle using one Raspberry Pi station and a controlled entrance test.

| Area | Planned course scope |
| --- | --- |
| Station | Raspberry Pi 5, suitable Grove interfaces, two ultrasonic sensors and environmental sensors |
| Local processing | Python crossing logic, occupancy estimates, timestamped measurements and local storage |
| Communication | Wi-Fi and an HTTP/REST interface exchanging JSON; periodic browser updates |
| Storage and monitoring | InfluxDB and a local Grafana dashboard for live and historical station data |
| Visitor application | Activity, time, distance and access inputs; explained recommendations with visible data freshness |
| Local feedback | Grove 16×2 LCD for local feedback. The display has a standalone diagnostic. |
| Optional addition | NFC reader, compatible test cards/tags, activity selector and temporary check-in sessions |
| Validation | Manual counting comparisons, sensor checks and a short, supervised, sheltered field test |

The initial prototype would use mains power and a suitable USB-C supply. Hardware interfaces, voltages, connectivity, sensor placement and actual energy use must be checked during implementation.

### Beyond the initial MVP

The following belong to the wider vision or need separate validation:

- A network of stations covering multiple parks and all entrances of monitored areas.
- MQTT communication between stations and a central service, with LoRaWAN for suitable remote nodes.
- ThingsBoard, Grafana Cloud or other managed infrastructure when scale justifies it.
- Battery or solar operation, subject to a measured energy budget and continuous counting requirements.
- Permanent outdoor installations with tested weather protection and secure mounting.
- Richer forecasting and additional interface accessibility features, such as screen-reader support and text alternatives to audio, identified as add-ons in the proposal.

Individual bench and table availability is outside the MVP. The prototype would also not provide certified environmental measurements or guaranteed occupancy accuracy.

## Proposed architecture

```mermaid
flowchart LR
    ULTRASONIC[Two ultrasonic sensors] --> PI[Raspberry Pi 5 / Python]
    ENV[Environmental sensors] --> PI
    NFC[Optional NFC and activity selector] --> PI
    PI --> LOCAL[Local storage]
    PI --> LCD[Grove 16×2 LCD]
    PI <-->|Wi-Fi / HTTP / JSON| API[HTTP/REST service]
    PLACE[Surveyed place data and optional open data] --> REC[Access filtering and activity ranking]
    API <--> REC
    API --> DB[InfluxDB]
    DB --> GRAF[Grafana / management dashboard]
    WEB[Visitor web application] <-->|HTTP / JSON| API
```

This is the logical design. The environmental station and entrance counter run separately, and the LCD has a standalone diagnostic. A local demonstration could operate without Internet access, while external data integrations or remotely hosted services would require connectivity. The station is intended to keep processing crossings and storing records during network interruptions while powered, then synchronize with timestamps and unique record identifiers to avoid duplicate processing.

## Privacy and responsible deployment

The prototype uses anonymous ultrasonic counting and sound-level measurements without recording or transmitting audio. Optional NFC sessions would use temporary identifiers. No camera-based monitoring is planned. The visitor application was intended to work without an account (since 9 December 2026 the prototype asks for an account, stored by the API since 10 December 2026, and NFC check-ins are linked to it to count distinct people; this needs team approval, see [accounts](docs/accounts.md)); location filtering would take place on the user's device without storing location, and personal access requirements would not be exposed to other visitors.

HTTP is proposed for controlled tests on an isolated local network. Deployment beyond that environment would require HTTPS, authenticated administration and device credentials; future MQTT connections would use TLS. These are design requirements to implement and verify, not current security guarantees.

Environmental goals include modular, repairable hardware, measured power consumption, responsible end-of-life handling and placement that avoids disturbing wildlife.

## Planned development stages

The proposal originally outlined five stages. The later [initial project plan](Documents/Project%20Initial%20Plan.pdf) narrows that sequence to three dated sprints, which the GitHub backlog follows. These remain planned outcomes, not completed milestones.

| Sprint | Planned outcome |
| --- | --- |
| 1 · 3–17 November 2026 | Set up the project and board, test the selected sensors and LED, define shared records, compare entrance counts with manual observations and show local station status |
| 2 · 17 November–3 December 2026 | Connect station acquisition to HTTP/JSON, storage, Grafana and a simple interface for quiet studying and socialising with access checks |
| 3 · 3–11 December 2026 | Validate the integrated prototype, check reproducible setup and prepare documentation, the release and submission |

The dated plan selects infrared, temperature/humidity, noise and light for Sprint 1; UV, gas sensing and NFC remain optional. See the [Sprint 1 task guide](docs/scrum/sprint-1.md) for the issue list and module boundaries.

## Repository and getting started

### Standalone NFC payload test

The [RFID2 diagnostic](src/naturematch/tools/hardware/read_nfc.py) targets the
M5Stack Unit RFID2 (WS1850S, I²C address `0x28`). It detects NFC-A tags and
reads a single Type 4 NDEF Text record, such as the text presented by an Android
HCE emulator. Use the emulator's **Text** mode and enter a synthetic value.

Run from the repository root on the Raspberry Pi with I²C enabled and `smbus2`
installed in the Python environment. Confirm the reader's 5 V supply, wiring,
and 3.3 V-safe I²C levels for your exact HAT before powering the setup.

```bash
python3 src/naturematch/tools/hardware/read_nfc.py --samples 60 --interval 0.5
```

Hold the unlocked phone near the reader with emulation active. The JSON line
should show `"present": true` and `"payload": "activity=study"` under `card`.
Remove the phone, change the text to `activity=socialise` and tap again to
verify the new payload. A detected Type 4 tag whose text cannot be read reports
`"payload": null` and an error. The diagnostic supports a single text record
up to 1,024 NDEF bytes. Other NFC-A tags still report detection.

The [software-only tests](tests/unit/test_nfc_tool.py) use a simulated reader
and phone. The Pi, RFID2 and Android app still need a physical bench test.

### Standalone LCD test

With the Pi powered off and unplugged, connect the **Grove 16x2 LCD (White on Blue)**
to any **I2C** socket on the Grove Base Hat. Use the four-pin Grove cable.
The display uses 3.3 V from the HAT and address `0x3E` on I2C bus 1.
See the [pin inventory](docs/hardware/pin-inventory.md#connecting-the-lcd).

After powering up, enable I2C under **Interface Options → I2C** in
`sudo raspi-config` if needed. From the repository root, run the
[LCD test script](src/naturematch/tools/hardware/test_lcd.py) in your Pi Python
environment. If the environment lacks `smbus2`, install it there with
`python -m pip install smbus2`.

```bash
PYTHONPATH=src python -m naturematch.tools.hardware.test_lcd --config config/station.yaml
```

Look for `NatureMatch` on the top row and `1234567890123456` on the bottom row.
The script leaves both lines on the display. Use `--line1 "your text"` and
`--line2 "your text"` to replace the defaults. Each line accepts up to 16
printable ASCII characters. `--help` works without `smbus2`.

If the script reports a write error, check that `/dev/i2c-1` exists and that
your account can access it. If `i2c-tools` is installed, use
`i2cdetect -y 1 0x3e 0x3e` to check for the LCD address. The script uses the
[Seeed JHD1802 I2C protocol](https://github.com/Seeed-Studio/grove.py/blob/master/grove/display/jhd1802.py)
through `smbus2`. Software checks use a mocked I2C bus. Physical operation on the
Pi 5 and integration with station feedback still need validation.

### Standalone temperature/humidity test

The [base sensor test](src/naturematch/tools/hardware/read_temperature_humidity.py)
is implemented for **Grove DHT11/DHT22 only**, using the
[Seeed Python DHT driver](https://github.com/Seeed-Studio/Seeed_Python_DHT).
The physical sensor model, voltage/interface compatibility, wiring and Pi 5 driver
support must be confirmed before use. D16/BCM 16 in the
[pin inventory](docs/hardware/pin-inventory.md) is only a provisional reservation.
I2C sensors such as DHT20/SHT31 require a different driver; this script does not support them.

In a Raspberry Pi virtual environment with compatible `grove.py` and
`seeed-python-dht` installed, the following is an example **only after confirming
a DHT11 on BCM 16**:

```bash
python src/naturematch/tools/hardware/read_temperature_humidity.py --model 11 --pin 16
```

Use `--model 22` for a confirmed DHT22. The default is ten attempts, at least two
seconds apart; change these with `--samples` and `--interval`. Stop with Ctrl+C.
`--help` works without hardware dependencies. Each JSON line includes station ID
(`--station-id`, default `sensor-test`), UTC observation time, units and quality.
Readings are experimental and are not evidence of calibrated accuracy. Failed reads
produce null values with `missing`/`invalid` quality; they never reuse an old value.
Exit status is 0 if every attempt produced an in-range reading, 1 for initialization
or any reading failure, 2 for invalid arguments, and 130 for interruption during sampling.

The script intentionally uses the driver's private `_read()` single-attempt method:
its public `read()` can silently substitute cached readings or initial zeros after
failure. Check this interface when upgrading the driver. This diagnostic remains
standalone; the station DHT adapter produces shared `Observation` records for API
ingestion. Neither path establishes physical sensor accuracy.

Software-only checks (mocked hardware) can run without third-party packages:

```bash
python -m unittest discover -s tests/unit -p test_temperature_humidity_tool.py
```

Physical sensor operation and Pi 5 compatibility have not been validated.

### Standalone noise sensor test

The [noise sensor test](src/naturematch/tools/hardware/read_noise.py) reads an
analog Grove sound module through the Grove Base Hat ADC. The exact module model
is unconfirmed. It reports experimental raw ADC counts (0–4095), **not calibrated
sound levels in dB**, and does not record or transmit audio.

Confirm the module model, voltage/interface compatibility, wiring and Pi 5 driver
support before use. A0 is a provisional socket reservation. In a Raspberry Pi
environment with compatible `grove.py` installed and Base Hat I2C configured,
after confirming A0, run:

```bash
python src/naturematch/tools/hardware/read_noise.py --channel 0
```

`--channel` selects a HAT ADC channel, not a BCM GPIO number. The ADC I2C address
defaults to `0x08`, which responded for the tested A0 sound sensor and A2 light
sensor on 3 December 2026. Use `--address` to select another address only after
confirming the HAT configuration. The address is included in each JSON record. The
default is ten attempts two seconds apart; `--samples`, `--interval` and
`--station-id` can change those values. `--help` works without hardware
dependencies. Each JSON line contains the station ID, UTC time, module/channel,
I2C address, raw value/unit and quality.
Failed reads produce `null` with `missing` or `invalid` quality; previous values
are never reused. Driver messages go to stderr to preserve JSON output. Exit
codes are 0 for all in-range reads, 1 for initialization or any read failure,
2 for argument errors and 130 for Ctrl+C during sampling. In-range readings
remain experimental; a numeric ADC result alone does not establish accuracy.

Software-only checks with mocked ADC hardware:

```bash
python -m unittest discover -s tests/unit -p test_noise_tool.py
```

Physical sensor operation and Pi 5 compatibility have not been validated.

### Standalone light sensor test

The [light sensor test](src/naturematch/tools/hardware/read_light.py) targets the
reported **Grove Light Sensor V1.2**, an analog module, through the Grove Base Hat.
It uses `grove.adc.ADC.read_raw()` from
[Seeed grove.py](https://github.com/Seeed-Studio/grove.py/blob/master/grove/adc.py)
and reports experimental 12-bit ADC counts (0–4095), **not lux**. It does not
support I2C light modules. The diagnostic remains standalone; the station adapter
uses the same ADC-count representation for API ingestion.

Confirm voltage/interface compatibility, wiring and Pi 5 driver support before
use. A2 remains a provisional socket reservation. In a Raspberry Pi environment
with compatible `grove.py` installed and Base Hat I2C configured, after confirming
A2, run:

```bash
python src/naturematch/tools/hardware/read_light.py --channel 2
```

`--channel` selects a HAT ADC channel, not a BCM GPIO number. `--address` selects
the HAT ADC I2C address (default `0x08`, which responded in the reported Pi test).
Like the temperature script, this defaults to ten attempts two seconds apart and
accepts `--samples`, `--interval` and `--station-id`. The interval must be finite and positive.
`--help` needs no hardware dependencies. Each JSON line contains station ID, UTC
time, module/channel, raw value/unit and quality. Failed reads produce `null`
with `missing` or `invalid` quality; previous values are never reused. Driver
messages go to stderr to preserve JSON output. Exit codes are 0 for all in-range
reads, 1 for initialization or any read failure, 2 for argument errors and 130
for Ctrl+C during sampling. In-range readings remain experimental, and a numeric
ADC result alone does not prove that the sensor is connected or accurate. The
station light adapter uses the same experimental raw-count representation for API
ingestion; it does not convert ADC counts to lux.

Software-only checks with mocked ADC hardware:

```bash
python -m unittest discover -s tests/unit -p test_light_tool.py
```

Physical sensor operation and Pi 5 compatibility have not been validated.

### Unified sensor acquisition and API ingestion

Start the API with `make run-api` in the activated project environment, or use
the loopback-only Uvicorn command below. Open [Swagger UI](http://localhost:8000/)
to send simulated requests, inspect responses and browse the schemas.
`/docs` opens the same UI and `/openapi.json` serves the machine-readable contract.
Swagger UI loads its core assets from jsDelivr.

The HTTP handlers live together in
[`routes.py`](src/naturematch/service/api/routes.py). App setup is in
[`app.py`](src/naturematch/service/api/app.py), and storage remains under
`service/storage/`.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/observations` | Send a JSON array of observations. |
| POST | `/batches` | Send crossings and observations for a single station. |
| GET | `/stations/{station_id}/latest` | Read the latest received observation per metric. |
| GET | `/stations/{station_id}/crossings` | Read confirmed crossings in timestamp order. |
| GET | `/recommendations?activity=quiet_studying` | Assess registered places and return the best suitable candidate. |
| POST | `/checkins` | Upload NFC check-in events from the reader (see [check-in](docs/checkin.md)). |
| GET | `/stations/{station_id}/checkins` | Read check-in events. |
| GET | `/stations/{station_id}/checkins/summary` | NFC totals: checked in now, distinct people, visits. Not occupancy. |
| POST | `/auth/register`, `/auth/login`, `/auth/logout` | Visitor accounts (see [accounts](docs/accounts.md)). |
| GET, DELETE | `/auth/me` | Current account; delete it with its visit links. |
| POST, GET | `/me/visits` | Link a check-in session to your account; list your visits. |
| GET | `/health` | Check whether the API process is responding. |

These paths replace the earlier `/api/v1` routes. Update the API and station
software together. The station still takes the same base URL with `--api-url`.
See [recommendations and the two-place demo](docs/recommendations.md) for the
request format, scoring rules and commands.

#### Run the environmental station on the Pi

The [station runner](src/naturematch/station/main.py) samples the enabled sensors
at `sampling.environment_s` in [station YAML](config/station.example.yaml).
The same file defines `ultrasonic` and `lcd` wiring for the separate
entrance tools and LCD diagnostic when called with `--config`.
Optional NFC uses a standalone diagnostic.
The DHT adapter reads the digital temperature/humidity module. The light and
sound adapters read the Grove Base Hat ADC via I2C. A cycle with all three
enabled yields four observations: temperature (`C`), humidity (`%`), light and
noise (both raw `ADC counts`). Each observation has a unique ID, station ID,
UTC timestamp, metric, value, unit, and quality. Failed or invalid readings
carry `null` and a `missing` or `invalid` quality status.

The runner writes each cycle to `data/environment-outbox.sqlite3` before sending.
A background thread sends the JSON batch to `POST /batches` and removes it
after the API accounts for every record as accepted or already received.
When delivery fails, the Pi keeps sampling
and retries the queued records with their original IDs and timestamps. The API
counts identical resends as duplicates and rejects conflicting IDs with HTTP 409.
With Docker Compose it acknowledges new records after InfluxDB confirms the
write. If storage is unavailable, the API returns HTTP 503 and the Pi keeps the
batch for retry. A development API started without InfluxDB settings uses memory.

Use the API server's base URL as `API_URL` in
`~/.config/naturematch/station.env` for the user running the station. The runner
checks `--api-url`, the exported `API_URL`, the file and finally YAML `api_url`,
in that order. From the repository root in the Pi's project Python environment,
try one sample with a separate demo station ID and temporary database:

```bash
PYTHONPATH=src python -m naturematch.station.main --simulate --once \
  --station-id demo-pi --outbox "$(mktemp -d)/demo.sqlite3"
```

From the Pi, use the same API base URL to check connectivity and read the results.
For example, replace `192.168.10.20` with the server's IP on the isolated test network.

```bash
curl -fsS http://192.168.10.20:8000/health
curl -fsS http://192.168.10.20:8000/stations/demo-pi/latest
```

Look for four `simulated` readings in the second response. For physical readings, verify model,
voltage, connections and drivers using the [hardware inventory](docs/hardware/pin-inventory.md)
and the standalone sensor checks above. Confirm the settings in
`config/station.yaml` (copy the example if needed), then run:

```bash
PYTHONPATH=src python -m naturematch.station.main
```

Add `--once` to take one sample and exit after an upload attempt. A failed
one-shot upload exits with status 1 and leaves the batch queued. Omit
`--once` for continuous sampling. Use the YAML station ID when querying data.
For a Compose API on an isolated LAN, see [server binding](docs/installation.md#local-api-and-influxdb-on-docker-desktop).

#### Send ultrasonic crossing events from the Pi

Run the ultrasonic pipeline in a second terminal. The paired reader emits
distance samples and the counter uses the order in which the two zones become
occupied to confirm entries and exits. It sends a crossing event and an
occupancy observation to `POST /batches`. While it keeps receiving samples,
it also publishes the current count at least once per minute between crossings,
preserving any stale quality status. Its retry queue,
`data/station-outbox.sqlite3`, is separate from the environmental queue.
Use the same station ID for both processes to see occupancy and environmental
observations in one latest-reading response. Voluntary NFC check-ins are
separate.

Start from a known count and replace the example thresholds with values measured
for your passage. The settings file is used here as a shell assignment:

```bash
. ~/.config/naturematch/station.env
PYTHONPATH=src python -m naturematch.tools.hardware.read_ultrasonic_pair --config config/station.yaml \
  --samples 600 --interval 0.1 --station-id NM-01 \
  | tee crossing-pairs.jsonl \
  | PYTHONPATH=src python -m naturematch.tools.count_people --config config/station.yaml \
      --initial-count 0 \
      --a-enter-cm 65 --a-clear-cm 75 \
      --b-enter-cm 80 --b-clear-cm 90 \
      --api-url "${API_URL:?Set API_URL in station.env}"
```

Compare the directions and occupancy against a manual tally, then query
`/stations/NM-01/latest` and `/stations/NM-01/crossings`. Whole-area occupancy
requires every entrance to be covered. Keep plain HTTP restricted to controlled
isolated-network tests.

#### Simulate a crossing upload without sensors

The counter can generate one entry and one exit using synthetic ultrasonic
distance pairs. Those pairs pass through the same detection logic and upload
queue as physical readings. From the repository root on the Pi, use the
project Python environment and your existing API URL:

```bash
. ~/.config/naturematch/station.env
PYTHONPATH=src python -m naturematch.tools.count_people --simulate \
  --initial-count 0 --a-enter-cm 65 --a-clear-cm 75 \
  --b-enter-cm 80 --b-clear-cm 90 --api-url "$API_URL"
curl -fsS "$API_URL/stations/demo-crossings/crossings" | python3 -m json.tool
curl -fsS "$API_URL/stations/demo-crossings/latest" | python3 -m json.tool
```

Each run adds one `in` and one `out` event and sends the occupancy snapshots
0, 1, and 0. The latest occupancy is 0 with quality `simulated`. The default
station ID is `demo-crossings`. To test the same station ID as the physical Pi,
pass `--demo-station-id NM-01` and query `/stations/NM-01/crossings` and
`/stations/NM-01/latest`. Those events appear alongside any existing crossing
history for `NM-01`, and the simulated snapshots can become its latest occupancy.
Simulation uses a separate queue at `data/demo-crossings-outbox.sqlite3`.
The counter reports whether the API acknowledged all queued batches and leaves
unsent batches on disk for retry. Rerunning creates a new entry and exit in
addition to retrying any existing batches.

Each crossing upload is a JSON object sent to `POST /batches`. The `events`
list contains the direction, event ID, station ID, and UTC observation time.
The `observations` list contains the resulting occupancy with its own ID.
The first batch contains only the starting occupancy. InfluxDB stores crossings
under `nm_crossing` and occupancy under `nm_observation`.

### Standalone ultrasonic distance test

The [ultrasonic sensor test](src/naturematch/tools/hardware/read_ultrasonic.py)
targets the **Grove Ultrasonic Distance Sensor V2.0**, confirmed by the user on
17 November 2026, connected through the Grove Base Hat. This implements a distance
diagnostic for the revised hardware inventory; the original proposal uses infrared.
It does not implement crossing detection, occupancy counting or station integration.

Confirm voltage/interface compatibility, actual socket wiring and Pi 5 driver
support before use. D5 and D18 remain provisional reservations, using BCM numbers,
not physical header positions. With compatible `grove.py` installed, **if the
sensor's signal is confirmed on D5/BCM 5**, run:

```bash
python src/naturematch/tools/hardware/read_ultrasonic.py --pin 5
```

Use `--pin 18` only for a sensor confirmed on D18/BCM 18. Test each sensor
separately; avoid running two copies together because ultrasonic transmissions
can interfere. This script supports the single-SIG Grove ranger, not separate
TRIG/ECHO modules or GrovePi+ interfaces. Power down before changing connections,
as the [manufacturer warns against hot plugging](https://wiki.seeedstudio.com/Grove-Ultrasonic_Ranger/).

The format matches the other diagnostics: ten attempts, two seconds apart by
default; `--samples`, `--interval` and `--station-id` override these. `--pin` is
required and `--help` needs no hardware dependencies. Each JSON line includes
station ID, UTC time, model, BCM pin, distance in cm and quality. Values within
the manufacturer's specified 2–350 cm range remain `experimental`; no echo or
read failures produce `null` with `missing` quality, while malformed/out-of-range
values produce `null` with `invalid` quality. No earlier reading is reused.
Driver messages go to stderr. Exit codes are 0 for all in-range reads, 1 for
initialization or any reading failure, 2 for invalid arguments and 130 for Ctrl+C
during sampling.

The script intentionally calls the driver's private `_get_distance()` method for
one attempt: the public `get_distance()` retries indefinitely on missing echoes.
Recheck this interface when upgrading
[Seeed grove.py](https://github.com/Seeed-Studio/grove.py/blob/master/grove/grove_ultrasonic_ranger.py).
The driver times pulses in software; its iteration limits are not a strict
wall-clock timeout and timing/accuracy on Pi 5 remain unverified.

Software-only checks with mocked hardware:

```bash
python -m unittest discover -s tests/unit -p test_ultrasonic_tool.py
```

For a physical bench check, compare readings to manually measured distances at
several points within the specified range using a broad, flat target; record
errors and missing readings. Repeat separately for each sensor. No physical
sensor operation, calibrated accuracy or Pi 5 compatibility has been validated here.

### Paired ultrasonic distance test

The [paired ultrasonic test](src/naturematch/tools/hardware/read_ultrasonic_pair.py)
reads the same Grove V2.0 modules on the configured pins (**BCM 5 and BCM 18**
in both shipped configurations), combining both results
in one JSON line per pair. After checking voltage, socket wiring and driver
compatibility, run in the same Raspberry Pi environment:

```bash
PYTHONPATH=src python -m naturematch.tools.hardware.read_ultrasonic_pair --config config/station.yaml
```

Defaults are ten pairs, with two seconds after each pair. `--samples`,
`--interval` (at least 0.1 seconds) and `--station-id` are supported.
The script reads the configured A pin, waits 0.1 seconds, then reads the configured B pin. This is initial
bench-test spacing to limit interference, not validated acoustic isolation.
Do not run other ultrasonic diagnostics concurrently.

The combined record has station ID, emission time, model and a `sensors` array.
Each sensor retains its BCM pin, individual UTC observation time, distance in cm,
quality and optional error. These are sequential readings, not simultaneous
measurements or an averaged distance. A failed read becomes `null` without
discarding the other sensor's reading or reusing earlier values. Range checks,
private single-attempt driver usage and exit codes match the single-sensor test.
If initialization fails, no measurement records are emitted. No crossing or
occupancy logic is included, and physical operation remains unverified.

Software-only checks:

```bash
python -m unittest discover -s tests/unit -p 'test_ultrasonic*tool.py'
```

### Standalone ultrasonic people counter

The [people counter](src/naturematch/tools/count_people.py) reads JSON lines from
the paired ultrasonic diagnostic and adds the detected zone, crossing direction,
and estimated occupancy to each record. The crossing logic lives in
[the station counter package](src/naturematch/station/counter/). It runs locally
with Python 3.11 or newer. Live acquisition also needs the working Grove setup
described above. The counter can deliver confirmed crossings through the
[API pipeline](#send-ultrasonic-crossing-events-from-the-pi).

From the repository root, test with simulated sensor readings. This command
needs no third-party packages or Pi.

~~~bash
PYTHONPATH=src python -m unittest discover -s tests/unit -p test_people_counter.py
~~~

On the Pi, first verify both distances using the paired diagnostic. For the
counting run, use a sheltered, single-file test passage with A on the outside and
B on the inside. Aim the sensors across the passage so each returns a stable
background distance when clear. Check that a walking person can activate each
zone on its own and briefly activate both between them. Use the measured
near-person and empty-passage distances to set separate enter and clear thresholds
for each zone, with the enter threshold lower than the clear threshold.

Start with both zones clear and a known headcount. In the example below, the
test area has been confirmed empty and the wiring verified at BCM 5 and BCM 18.
The logger waits 0.1 seconds between pings and another 0.1 seconds between pairs.
Run from the repository root in the same Pi environment as the paired diagnostic.

~~~bash
PYTHONPATH=src python -m naturematch.tools.hardware.read_ultrasonic_pair --config config/station.yaml --samples 600 --interval 0.1 \
  | tee crossing-pairs.jsonl \
  | PYTHONPATH=src python -m naturematch.tools.count_people --config config/station.yaml --initial-count 0 \
      --auto-calibrate
~~~

Keep the passage clear until the counter reports `Calibration ready` on stderr.
It waits for 10 consecutive valid distance pairs and averages them. Each zone
becomes occupied at or below 50% of its own baseline and clears at or above 90%.
The thresholds stay fixed for that run. Calibration fails if input ends before
10 valid pairs in a row arrive, or if the occupied threshold would be below 2 cm.
Counting and publication of new observations begin after calibration. If people
in your passage never get within half the
clear distance, use all four manual threshold options instead and choose them from
measured clear and occupied distances. To upload, add `--api-url` as shown in the
[API pipeline](#send-ultrasonic-crossing-events-from-the-pi).

An entry emits **in** and increases the count by one after the sequence
**clear → A → both → B → clear**. An exit reverses that sequence. Reversals,
skipped states, and crossings that take longer than 2.5 seconds are discarded.
An unknown reading or a gap over 0.5 seconds discards any active crossing.
After an unknown reading, a sampling gap, or an exit at zero, the estimate
stays marked **stale** until you reconcile against a manual count and restart
with a known headcount. The numeric value continues to reflect observed crossings.
Use **--help** for timing options. To replay a run, run the counter command
alone with input redirected from **crossing-pairs.jsonl**.

Use the [entrance validation protocol](docs/validation/protocol.md) to compare
directions and counts against a manual tally. The two sensors are read
sequentially, so fast or closely spaced crossings may skip a required state.
Physical timing, placement, and count accuracy remain unverified.

The repository contains project documentation and an initial source, configuration and tooling scaffold, including test files and unfinished sensor adapters. This supersedes the earlier documentation-only description; those files do not establish a working or hardware-validated application. Setup, wiring, execution and test instructions must be checked and updated as the Sprint 1 tasks are completed.

- [Project proposal](Documents/IoTChallenge.pdf): system purpose, architecture, scope, risks and initial sprint plan.
- [Initial project plan](Documents/Project%20Initial%20Plan.pdf): dated three-sprint development plan.
- [Sprint 1 task guide](docs/scrum/sprint-1.md): clear issue names, module responsibilities and starting order.
- [Agent instructions](AGENTS.md): repository guidance for future coding agents.

## Team

Aimar Pagonabarraga · Alessandro Berti · Leire Larrauri
