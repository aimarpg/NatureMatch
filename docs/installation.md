# Installation

## Local API and InfluxDB on Docker Desktop

Open Docker Desktop. In the repository's private `.env` file (create it
if needed), set
`NM_INFLUX_TOKEN` to an InfluxDB token with **read and write** permission
for the API's bucket. The defaults are shown below.

```dotenv
NM_INFLUX_ORG=naturematch
NM_INFLUX_BUCKET=observations
NM_INFLUX_TOKEN=replace-with-your-read-write-token
```

From the repository root, build and start both services:

```bash
docker compose --env-file .env -f deploy/docker/compose.yml up --build --wait
```

- Open `http://127.0.0.1:8000/docs` to try the API.
- Open `http://127.0.0.1:8086` for the InfluxDB UI. The existing local
  setup uses organization `naturematch` and bucket `observations`.

If another process is already using port 8000, set `NM_API_PORT=8001` in
`.env` or prefix the startup command with `NM_API_PORT=8001`. Then use port
8001 for the API in both the browser and the Pi's API URL.

Compose configures the API to store accepted station records in InfluxDB.
Running `nm-api` directly without `NM_INFLUX_URL` uses temporary in-memory
storage for development.

To let a Pi on a controlled, isolated test network reach the API, set
`NM_API_BIND_ADDRESS` to the Mac's IP address on that network in the
repository's `.env` file and rerun the startup command. Use the same
address and published API port in the Pi's API URL. InfluxDB stays reachable from
the Mac at port 8086 and from Compose services at `http://influxdb:8086`.

### One-time database setup

Compose expects the existing named volume `naturematch-influx-volume`.
On a new machine, create it with `docker volume create naturematch-influx-volume`
before the first start. Open the InfluxDB UI after startup to initialize
the database and create its initial account, organization, and bucket.
On a fresh volume, start just the database with
`docker compose -f deploy/docker/compose.yml up --wait influxdb`, then
create the token in **Load Data → API Tokens** before starting the API.

If you still have a standalone container named `naturematch-influx`, stop
and rename it once before starting Compose. Keep the old container stopped
while Compose uses the volume.

```bash
docker stop naturematch-influx
docker rename naturematch-influx naturematch-influx-standalone
```

The named volume `naturematch-influx-volume` is mounted at
`/var/lib/influxdb2` inside the container. Docker Desktop stores volumes
inside its Linux virtual machine. On macOS, **Settings → Resources →
Advanced → Disk image location** shows the location of that VM disk.
`docker volume inspect naturematch-influx-volume` shows the path inside
the VM.

Stop the stack with `docker compose -f deploy/docker/compose.yml down`.
The external data volume survives this command.

### InfluxDB token

InfluxDB stores its token permissions in the database on the volume. It
does not recreate or reload those tokens from `.env` when it restarts.
Compose passes `NM_INFLUX_TOKEN` to the API, which uses it to write records
and check previous IDs. `CHECK_INFLUX_TOKEN` is separate and is used by the
standalone Python test. After changing a Compose setting, rerun the startup
command to apply it.

### Reading records written by the API

A successful `POST /batches` or `POST /observations` receipt in Compose
means the records were stored. HTTP `503` means the station should retry
with the original IDs and timestamps. The API checks stored IDs before
writing, so replays also work after an API restart. Keep one API worker
and one writer deployment for this bucket. Each record has a unique
`record_key` tag to preserve distinct points with the same timestamp.
This increases series cardinality (the number of unique tag combinations)
and should be revisited before a large deployment.

In InfluxDB Data Explorer, choose the configured bucket and look for:

- `nm_observation` for sensor and occupancy observations. Filter by
  `station_id` and `metric`, and select the numeric `value` field. If a
  sample is missing, it has a quality tag and a `record` field with a
  null value in the JSON, so it remains visible without inventing a zero.
- `nm_crossing` for confirmed entrance crossings. Filter by
  `station_id` and `direction`. Each crossing point has `count=1`.

The `/stations/{station_id}/latest` and
`/stations/{station_id}/crossings` API routes read that same storage.
`/health` checks the API process. To check storage, send a labeled
simulated batch from Swagger and read it back through the station routes.

### Reading standalone test data

[check_influx.py](../tools/check_influx.py) writes a simulated 21.5 °C
reading under the measurement `demo_temperature`. The current local
instance also has a scraper named `new target` that stores InfluxDB's own
operating metrics in `observations`.

In the InfluxDB UI, open **Data Explorer → Script Editor**, submit the
query below, and enable **View Raw Data** to see just the simulated
readings in a table.

```flux
from(bucket: "observations")
  |> range(start: 1970-01-01T00:00:00Z)
  |> filter(fn: (r) => r._measurement == "demo_temperature" and r._field == "value")
  |> keep(columns: ["_time", "_value", "unit", "station_id", "quality"])
```
