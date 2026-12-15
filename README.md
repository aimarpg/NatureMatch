# NatureMatch

NatureMatch helps people choose a green space that suits their activity. A Raspberry Pi at the entrance estimates occupancy and measures local conditions. The visitor web app and Android app explain recommendations for **quiet studying** and **socialising**. A Grafana dashboard shows station readings and crossing history for operators.

[Hardware](#hardware-and-connections) · [Code structure](#code-structure) · [Start the server](#start-the-server) · [Run the full station](#run-the-full-station-on-the-pi) · [Inspect data](#inspect-data) · [Wiki page source](docs/wiki/Project-overview.md)

## How the prototype works

1. **Count crossings.** Two ultrasonic sensors monitor successive zones in a sheltered, single-file passage. A typical entry follows `clear → A → both → B → clear`. An exit follows the reverse sequence. The counter can infer a missed A-only or B-only phase and tolerate a brief return to `both` before the passage clears. When one phase is missed, the inferred direction has less evidence and can be confused with a turnaround. The counter updates an estimate from a known starting headcount. Estimating occupancy for an entire area requires covering every entrance. If the count is stale or a crossing is missed, reconcile it against a manual headcount before restarting.
2. **Measure conditions.** The environmental process samples temperature, relative humidity, light and noise every 10 seconds by default. Each observation carries a record ID, station ID, UTC timestamp, metric, value, unit and quality. Failed readings carry a null value and a quality flag. Noise and occupancy are independent inputs. Sound and light are experimental ADC counts, with no conversion to dB or lux. The station stores no audio.
3. **Synchronise and explain.** Separate Pi processes queue environmental observations, crossing batches and optional NFC events locally. They use HTTP/JSON to upload them and retry delivery with the original record IDs and timestamps. FastAPI stores the records in InfluxDB in the Compose setup. Grafana reads that history. The recommendation API compares all available scores, including scores based on labelled last-known readings. It returns the readings and reasons behind each score. The live web page fetches updates about every 10 seconds while visible. The visitor apps exclude places with unmet must-haves from suitable results and show unknown access separately. The live place registry currently has one candidate (`NM-01`, Campus garden) with unknown access and facilities. The presence of tables or benches gives no indication of whether one is free.
4. **Offer voluntary check-in.** A visitor prepares an activity in the Android app then taps the reader to check in or out. The LCD shows prompts and welcome or goodbye messages. Sessions end at check-out or expire after four hours by default. Check-in totals are displayed separately from occupancy and never affect the count or recommendations. The summary can associate a tap with a following crossing in the same direction within 20 seconds. This timing heuristic cannot identify a visitor or close a session from an anonymous exit. See [check-in](docs/checkin.md) and [recommendations](docs/recommendations.md).

**Scope and evidence.** The software implements these paths as a course prototype. Repository notes report demo data through API → InfluxDB → Grafana, software checks with simulated readings and a successful Android build. Manual count accuracy, environmental calibration and end-to-end operation with a physical Pi, phone and reader still need validation. The [proposal](Documents/IoTChallenge.pdf) and [initial plan](Documents/Project%20Initial%20Plan.pdf) specify infrared counting and an LED bar. The current hardware design uses ultrasonic counting and an LCD. The prototype login requirement and account-linked NFC visits change the proposal's account-free, anonymous design and await team approval. See [accounts](docs/accounts.md).

## Hardware and connections

The station is a **Raspberry Pi 5 with a Grove Base Hat**. The table shows the settings in [station YAML](config/station.example.yaml). Before powering up, verify the module revision, socket pinout, voltage and signal levels, and Pi 5 driver support against the [wiring inventory](docs/hardware/pin-inventory.md). Disconnect power before changing connections.

| Component | Configured connection on the Base Hat | Role |
| --- | --- | --- |
| Grove Ultrasonic Distance Sensor V2.0, A | D5, BCM GPIO 5 | Outside detection zone |
| Grove Ultrasonic Distance Sensor V2.0, B | D18, BCM GPIO 18 | Inside detection zone |
| Digital DHT temperature/humidity sensor | D16, BCM GPIO 16 | Temperature in °C and relative humidity in %. The config selects DHT11. The driver also supports DHT22. |
| Analog Grove sound sensor | A0, HAT ADC channel 0, I²C address `0x08` | Raw noise response. Exact module revision is unconfirmed. |
| Grove Light Sensor V1.2 | A2, HAT ADC channel 2, I²C address `0x08` | Raw light response |
| M5Stack Unit RFID 2 (WS1850S), optional | Grove I²C, bus 1, address `0x28` | Reads voluntary Android NFC taps |
| Grove 16×2 white-on-blue LCD (JHD1802), actuator | Grove I²C, bus 1, address `0x3E` | Local check-in feedback |

D sockets use BCM GPIO numbers. A sockets use HAT ADC channels. The LCD and RFID reader share the I²C bus (SDA on BCM 2 and SCL on BCM 3). The Pi uses the network to reach the API. UV, gas sensing and a separate activity selector are outside the current station setup.

## Code structure

| Path | Responsibility |
| --- | --- |
| [`src/naturematch/station/`](src/naturematch/station/) | Pi entry points, sensor adapters, crossing logic, LCD driver, NFC sessions and SQLite upload queues |
| [`src/naturematch/tools/`](src/naturematch/tools/) | Paired ultrasonic reader, people counter, terminal dashboard, standalone diagnostics and demo publisher |
| [`src/naturematch/common/`](src/naturematch/common/) | Shared record models, units, quality statuses and configuration |
| [`src/naturematch/service/`](src/naturematch/service/) | FastAPI routes, InfluxDB storage, check-in summaries and SQLite visitor accounts |
| [`src/naturematch/assessment/`](src/naturematch/assessment/) | Activity scoring and explanations |
| [`src/naturematch/web/static/`](src/naturematch/web/static/) | Browser UI served by FastAPI (HTML, CSS and JavaScript with no build step) |
| [`android/`](android/) | Kotlin visitor app, API client and NFC card emulation |
| [`config/`](config/) | Station settings, place registry and activity profiles |
| [`deploy/`](deploy/) | Docker Compose, Grafana provisioning and systemd service templates |
| [`tests/`](tests/) | Unit, integration and Pi hardware checks |

## Start the server

On the API host, use Docker with Compose v2 and run these commands from the repository root. Create an ignored `.env` file with your InfluxDB 2.x endpoint (reachable from the containers), organisation, bucket and token. Use the same database for Grafana and the API.

```dotenv
NM_INFLUX_URL=https://influx.example.org
NM_INFLUX_ORG=naturematch
NM_INFLUX_BUCKET=observations
NM_INFLUX_TOKEN=<bucket-read-write-token>
GRAFANA_INFLUX_URL=https://influx.example.org
GRAFANA_INFLUX_ORG=naturematch
GRAFANA_ADMIN_PASSWORD=<choose-a-password>
```

For a new local database, start and initialise the optional `local-influx` service first, then set both InfluxDB URLs to `http://influxdb:8086`. See [one-time database setup](docs/installation.md#one-time-database-setup).

```bash
docker compose --env-file .env -f deploy/docker/compose.yml up -d --build --wait \
  && curl -fsS http://127.0.0.1:8000/health
```

| Default address on the API host | What to open |
| --- | --- |
| `http://127.0.0.1:8000/index.html` | Visitor web app. Use `?demo=1` for the labelled simulated view. |
| `http://127.0.0.1:8000/docs` | Swagger UI for API requests and response schemas |
| `http://127.0.0.1:8000/health` | API readiness and storage access. Expect `{"status":"ok"}`. |
| `http://127.0.0.1:3000` | Grafana. Open **NatureMatch / Park operations**. |

These addresses assume the default port and loopback binding. A Pi on another host needs a reachable API URL. Use plain HTTP only on a controlled, isolated test network. Device ingestion and operational data endpoints lack authentication, so keep them away from public networks. See [network setup](docs/installation.md#local-api-and-influxdb-on-docker-desktop) and [Android API configuration](docs/accounts.md#running-it).

### Try the API without Docker or a Pi

From the repository root with Python 3.11 or newer, run the API in memory in a shell without InfluxDB settings. In Swagger, use `POST /observations` or `POST /batches` to try the schemas. The two-place demo provides labelled simulated data. See [demo commands](docs/recommendations.md#run-the-two-place-demo).

For an activity comparison using the MVP Pi's real readings and a simulated second place,
see [Campus garden and Green plaza](docs/recommendations.md#compare-the-live-campus-garden-with-a-simulated-green-plaza).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m uvicorn naturematch.service.api.app:app --host 127.0.0.1 --port 8000
```

## Run the full station on the Pi

The full-station launcher runs temperature, humidity, light and noise sampling, the two-sonar
people counter, and NFC check-in/out with LCD feedback in one terminal. The Pi sends all three
streams to the same API under the `station_id` from your YAML. [Start the server](#start-the-server)
on the API host first to exercise InfluxDB, Grafana and the visitor apps.

On the Pi, use the repository root and Python 3.11 or newer. Confirm the attached devices and
I²C/GPIO access using the [wiring inventory](docs/hardware/pin-inventory.md). Stop any standalone
station services or diagnostics using the same devices before starting.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[pi]"
test -f config/station.yaml || cp config/station.example.yaml config/station.yaml
```

In `config/station.yaml`, set `simulate: false`, `checkin.enabled: true`, `checkin.upload: true`
and `lcd.enabled: true`. Review the sensor settings against your hardware. Replace the example
API address below with the address reachable from the Pi. Use HTTP only on an isolated test
network. The first command checks the API and storage.

```bash
export API_URL=http://192.168.10.20:8000
curl -fsS "$API_URL/health"
.venv/bin/python -m naturematch.station.full_station --initial-count 0
```

Use `0` only if you confirmed the area is empty. Otherwise pass the measured starting headcount.
Keep both entrance zones clear until the terminal says **Calibration ready**. To test a visit,
prepare an entry on the NFC-capable Android phone, tap and look for **Welcome!**, then walk
outside → inside. Prepare an exit, tap and look for **Goodbye!**, then walk inside → outside.
Compare the terminal's `ENTRY` and `EXIT` lines to your manual tally, including a walk without a tap.
Each line shows the Pi's local time, the estimated occupancy and its quality status.
Look for four environmental readings in the terminal at the configured interval. Use
[Inspect data](#inspect-data) to check observations, crossing records, and voluntary check-in
totals on the API. The Grafana dashboard reads the same history when the API uses InfluxDB.
Use Ctrl+C to stop all station processes.

### Watch the full station in a terminal dashboard

Start the station with both logs enabled. Use the measured starting headcount if the area has
people in it.

```bash
mkdir -p data/full-station
.venv/bin/python -m naturematch.station.full_station \
  --api-url "$API_URL" --initial-count 0 --log-ultrasonic \
  2>&1 | tee -a data/full-station/console.log
```

In a second terminal at the repository root, run the dashboard. It can attach to a station
already writing these logs.

```bash
.venv/bin/python -m naturematch.tools.station_dashboard
```

The sensor cards show each distance and reading quality. The occupancy card uses the
counter's estimate and quality status. The dashboard also shows recent entries and exits in
UTC, temperature, humidity, light, noise, the latest voluntary NFC event, and recent console
messages. The sonar header shows the observation time or how old the last pair is if readings stop.

The dashboard reads a recent portion of `console.log` and `ultrasonic-pairs.jsonl`, then follows
new lines. Ctrl+C closes the dashboard while the station continues running. Use `--once` for
a plain-text snapshot. For a custom station directory, put `console.log` in that directory and pass
the same `--data-dir` to both commands. The raw logs remain available for replay and grow while
logging is enabled.

The launcher retries uploads from local SQLite queues and saves NFC events in a local JSONL
spool in `data/full-station/`. Reuse this directory on restart to retry pending records and
restore NFC sessions. Use a separate `--data-dir` for each station or test dataset. To continue
with the standalone tools' default files for the same station, stop those tools and pass
`--data-dir data`. A second launcher using the same directory will refuse to start.

### Try the launcher without hardware

Start the [in-memory API](#try-the-api-without-docker-or-a-pi) in one terminal. From another,
run the same launcher in simulation mode:

```bash
.venv/bin/python -m naturematch.station.full_station --simulate --api-url http://127.0.0.1:8000
```

This sends one set of environmental readings, one entry and exit, and a scripted NFC check-in
and check-out under `demo-full-station`. LCD messages appear in the terminal. The simulated
crossings and taps exercise their upload paths independently. Inspect
`/stations/demo-full-station/latest`, `/stations/demo-full-station/crossings` and
`/stations/demo-full-station/checkins` on your test API. The simulation exits by itself and keeps
its queues in `data/demo-full-station/`.

## Run the environmental station on the Pi

The examples use the team's checkout path, `/home/iotgroup/NatureMatch`. Substitute your own path if it differs. Use Python 3.11 or newer. After verifying your Grove modules and enabling I²C, prepare the environment and review the station config.

```bash
cd /home/iotgroup/NatureMatch
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[pi]"
test -f config/station.yaml || cp config/station.example.yaml config/station.yaml
mkdir -p ~/.config/naturematch
```

Set `API_URL` in `~/.config/naturematch/station.env` for the user running the process, for example `API_URL=http://192.168.10.20:8000` on an isolated LAN. Use the actual API host, and check its `/health` from the Pi. The runner resolves the URL from `--api-url`, the exported environment, the settings file and then the station YAML, in that order.

For a software check, publish one cycle to a demo station ID and look for four readings marked `simulated` at `/stations/demo-pi/latest`.

```bash
PYTHONPATH=src .venv/bin/python -m naturematch.station.main --simulate --once \
  --station-id demo-pi --outbox "$(mktemp -d)/demo.sqlite3"
```

For continuous physical readings, set `simulate: false` and verify the sensor settings in `config/station.yaml`. Run the following in the foreground and stop with Ctrl+C. Add `--once` to take one cycle and attempt delivery.

```bash
PYTHONPATH=src .venv/bin/python -m naturematch.station.main
```

### Run environmental readings at boot

On Raspberry Pi OS, use the [systemd template](deploy/systemd/naturematch-station.service). Its defaults use `pi` and `/opt/naturematch`. For the example checkout above, edit the unit before installing it so `User` is `iotgroup`, `WorkingDirectory` is `/home/iotgroup/NatureMatch` and `ExecStart` uses that directory's absolute paths to `.venv/bin/nm-station` and `config/station.yaml`. Set `EnvironmentFile` to `/home/iotgroup/.config/naturematch/station.env`. The service user needs access to the Grove interfaces and write permission for the local data directory.

Install the adapted unit as `/etc/systemd/system/naturematch-station.service`. Stop any foreground environmental runner before starting it. This unit runs environmental acquisition only. Start the counter and optional NFC reader separately.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now naturematch-station.service
sudo journalctl -u naturematch-station.service -f
```

Stop the service and verify its state. `is-active` prints `inactive` and returns a nonzero status after a clean stop.

```bash
sudo systemctl stop naturematch-station.service
systemctl is-active naturematch-station.service
```

To stop it and remove it from startup:

```bash
sudo systemctl disable --now naturematch-station.service
```

### Standalone ultrasonic people counter

Run from the Pi checkout in Bash with `jq` installed. Position A outside and B inside. Start with a clear passage and use `--initial-count 0` only after confirming the monitored area is empty. Keep both zones clear until the counter reports `Calibration ready` after 10 consecutive valid distance pairs.

```bash
set -o pipefail
PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_ultrasonic_pair \
  --config config/station.yaml --station-id NM-01-live-test --samples 300 --interval 0.1 \
  | PYTHONPATH=src .venv/bin/python -m naturematch.tools.count_people \
      --config config/station.yaml --initial-count 0 --auto-calibrate \
  | jq --unbuffered -r 'select(.crossing != null) | [.crossing, .occupancy.value, .occupancy.quality] | @tsv'
```

The columns are direction (`in` or `out`), estimated occupancy and quality. This command prints confirmed crossings locally. For API uploads, add `--api-url "$API_URL"` to the **counter** after exporting `API_URL` in your shell. Set the **reader's** `--station-id` to the environmental station ID (`NM-01` by default) for an integrated run so the API can combine readings and associate taps with crossings for that station.

To review all pair records later, insert `tee crossing-pairs.jsonl` between the reader and counter. Compare the output against the [manual validation protocol](docs/validation/protocol.md). The sensors ping sequentially. Missing readings, timing gaps and an exit at zero can leave the estimate marked `stale`. Avoid running another ultrasonic diagnostic on the same pair during the test.

Auto-calibration sets each zone's occupied threshold at 80% of its measured clear distance and its clear threshold at 90%. During a crossing, the counter can skip an isolated pair with one unusable echo if valid pairs still show both zones occupied, then the destination zone alone, then both zones clear. The unusable pair stays `unknown` in the output and the occupancy estimate is marked `stale`.

### Test voluntary NFC check-in

On the Pi, set `checkin.enabled: true` in `config/station.yaml`. Use the Android app on an NFC-capable phone, prepare an entry or exit in the app, then tap it on the reader. Use this command to test the reader with the LCD disabled.

```bash
PYTHONPATH=src .venv/bin/python -m naturematch.station.checkin \
  --config config/station.yaml --no-lcd
```

Look for events in `data/checkins.jsonl` and, with upload enabled, at `/stations/NM-01/checkins`. Use `--no-upload` for a local-only run. Remove `--no-lcd` to exercise the connected display. For phone setup, expiry and troubleshooting, see the [check-in guide](docs/checkin.md).

<details>
<summary>Standalone hardware diagnostics</summary>

After verifying the wiring, run the relevant diagnostic from the Pi checkout. Keep other processes that use the same device stopped.

| Device | Command |
| --- | --- |
| Temperature and humidity | `PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_temperature_humidity --model 11 --pin 16` |
| Sound | `PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_noise --channel 0` |
| Light | `PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_light --channel 2` |
| One ultrasonic sensor | `PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_ultrasonic --pin 5` (use `18` for B) |
| Ultrasonic pair | `PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_ultrasonic_pair --config config/station.yaml` |

### Standalone NFC payload test

Use an Android NFC emulator in Text mode with a synthetic NDEF value such as `activity=study`. Look for `present: true` and the payload in the diagnostic output.

```bash
PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.read_nfc --samples 60 --interval 0.5
```

### Standalone LCD test

Expect `NatureMatch` on the top row and `1234567890123456` on the bottom row.

```bash
PYTHONPATH=src .venv/bin/python -m naturematch.tools.hardware.test_lcd --config config/station.yaml
```

</details>

## Inspect data

### API requests and logs

On the API host, set `API_URL` to the local address below. From the Pi or another client, use the same reachable URL you configured for the station. Replace `NM-01` if you used another station ID.

```bash
export API_URL=http://127.0.0.1:8000
curl -fsS "$API_URL/stations/NM-01/crossings" | python3 -m json.tool
curl -fsS "$API_URL/stations/NM-01/latest" | python3 -m json.tool
curl -fsS "$API_URL/stations/NM-01/checkins/summary" | python3 -m json.tool
```

The endpoints return confirmed crossings, the latest observation per metric and voluntary NFC totals, respectively. If the API returns HTTP 503 or startup fails, check storage reachability, the bucket and the token. On the Docker host, inspect the logs from the repository root.

```bash
docker compose --env-file .env -f deploy/docker/compose.yml logs --since=15m api
```

### InfluxDB Data Explorer

Open **Data Explorer → Script Editor** in InfluxDB. Adjust the bucket, station ID and time range to match your run.

<details>
<summary>Observation values from the last 30 minutes</summary>

```flux
from(bucket: "observations")
  |> range(start: -30m)
  |> filter(fn: (r) =>
    r._measurement == "nm_observation" and
    r.station_id == "NM-01" and
    r._field == "value"
  )
  |> group()
  |> sort(columns: ["_time"])
  |> keep(columns: ["_time", "metric", "_value", "unit", "quality"])
```

This view shows numeric readings. For missing values and their quality, filter for `_field == "record"` to inspect the stored JSON.

</details>

<details>
<summary>Entrance crossings from the last seven days</summary>

```flux
from(bucket: "observations")
  |> range(start: -7d)
  |> filter(fn: (r) =>
    r._measurement == "nm_crossing" and
    r._field == "count" and
    r.station_id == "NM-01"
  )
  |> keep(columns: ["_time", "station_id", "direction", "_value"])
  |> group()
  |> sort(columns: ["_time"], desc: true)
```

</details>

<details>
<summary>Latest voluntary check-in events from the last seven days</summary>

```flux
from(bucket: "observations")
  |> range(start: -7d)
  |> filter(fn: (r) =>
    r._measurement == "nm_checkin" and
    r._field == "crossing_status" and
    r.station_id == "NM-01"
  )
  |> rename(columns: {_value: "crossing_status"})
  |> keep(columns: ["_time", "station_id", "event", "activity", "quality", "crossing_status"])
  |> group()
  |> sort(columns: ["_time"], desc: true)
  |> limit(n: 10)
```

The API fills in `crossing_status` for retained taps on startup and refreshes it within
about five seconds of a new upload or a matching deadline. The 20-second window uses the
tap and crossing timestamps, so a delayed upload can still change an `unmatched` tap to
`matched`. NFC session expiry rows show `not_applicable`. See [check-in](docs/checkin.md).

</details>

### Export an account database snapshot

Run on the Docker host from the repository root while the API container is running. SQLite's backup API creates a consistent copy of the account database. The snapshot contains personal data and credential hashes. Keep it private and outside the repository. This exports accounts, tokens and visit links. Station observations and NFC events are in InfluxDB.

```bash
mkdir -p "$HOME/Downloads"
(
  umask 077
  snapshot=$(mktemp "$HOME/Downloads/naturematch-accounts.XXXXXX") || exit 1
  if docker compose --env-file .env -f deploy/docker/compose.yml \
      exec -T api python - > "$snapshot" <<'PY'
import sqlite3
import sys
from contextlib import closing

with closing(sqlite3.connect("file:/data/accounts.sqlite3?mode=ro", uri=True)) as db:
    with closing(sqlite3.connect(":memory:")) as snapshot:
        db.backup(snapshot)
        sys.stdout.buffer.write(snapshot.serialize())
PY
  then
    mv "$snapshot" "$snapshot.sqlite3" && printf '%s\n' "$snapshot.sqlite3"
  else
    rm -f "$snapshot"
    exit 1
  fi
)
```

## Verify the prototype

With the development dependencies installed, run the software suite from the repository root. The default configuration excludes tests marked as requiring physical hardware.

```bash
.venv/bin/python -m pytest
```

For hardware evidence, use the [entrance validation protocol](docs/validation/protocol.md) and record the actual wiring, placement and discrepancies against a manual tally. For the software data path, use the [Grafana verification walkthrough](docs/installation.md#verify-api-to-grafana-flow) with labelled demo records.

## Team

Aimar Pagonabarraga · Alessandro Berti · Leire Larrauri
