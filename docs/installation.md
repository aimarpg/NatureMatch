# Installation

## Local API and InfluxDB on Docker Desktop

If you already have the `observations` bucket, create an InfluxDB API token
with read and write permission for that bucket. Put it in the ignored
`.env` file at the repository root on the Mac that runs Docker.

```dotenv
NM_INFLUX_TOKEN=<paste-the-bucket-token-here>
```

Compose defaults to organization `naturematch` and bucket `observations`.
Set `NM_INFLUX_ORG` or `NM_INFLUX_BUCKET` in the same file if yours differ.
For a new database, follow the one-time setup below first. Then run from
the repository root with Docker Desktop running.

```bash
docker compose --env-file .env -f deploy/docker/compose.yml up --build --wait
```

- Open `http://127.0.0.1:8000/docs` to try the API.
- Open `http://127.0.0.1:8086` for the InfluxDB UI. The existing local
  setup uses organization `naturematch` and bucket `observations`.

If another process is already using port 8000, set `NM_API_PORT=8001` in
`.env` or prefix the startup command with `NM_API_PORT=8001`. Then use port
8001 for the API in both the browser and the Pi's API URL.

The API connects to `http://influxdb:8086` on the Docker network.
`GET /health` checks that the API can read its configured bucket. The
API acknowledges uploads after InfluxDB confirms the write, and returns
HTTP 503 when storage is unavailable. The Pi keeps its existing API URL
and retries queued batches. Only the API container needs the database token.

When using Tailscale Serve, keep the default loopback binding on the Mac
and keep Serve pointing to the published API port. The InfluxDB UI remains
on the Mac at port 8086.

To let a Pi on a controlled, isolated test network reach the API, set
`NM_API_BIND_ADDRESS` to the Mac's IP address on that network in the
repository's `.env` file and rerun the startup command. Use the same
address and published API port in the Pi's API URL. InfluxDB stays reachable from
the Mac at port 8086 and from Compose services at `http://influxdb:8086`.

### One-time database setup

Compose uses the existing named volume `naturematch-influx-volume`.
On a new machine, create the volume and start just InfluxDB first.

```bash
docker volume create naturematch-influx-volume
docker compose -f deploy/docker/compose.yml up -d influxdb
```

Open `http://127.0.0.1:8086` to initialize the database. Create the
organization, bucket, and token before starting the API.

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

InfluxDB stores token permissions on its data volume. Compose passes
`NM_INFLUX_TOKEN` to the API container. After changing it, rerun
`docker compose up` with the same Compose file to apply the change.
`CHECK_INFLUX_TOKEN` is used by the standalone Python database test.

### Verify station uploads

Send a simulated batch from the Pi using the
[station runner](../README.md#run-the-environmental-station-on-the-pi).
Read its station ID with `GET /stations/{station_id}/latest`. Restart only the
API with `docker compose -f deploy/docker/compose.yml restart api`, wait
for `/health`, and repeat the GET. The same observation IDs and timestamps
should still be there.

In the InfluxDB UI, open **Data Explorer → Script Editor** to inspect your
stored temperature history. Change the bucket or station ID in the query
if needed.

```flux
from(bucket: "observations")
  |> range(start: -1h)
  |> filter(fn: (r) => r._measurement == "nm_observation")
  |> filter(fn: (r) => r.station_id == "demo-pi" and r.metric == "temperature")
  |> filter(fn: (r) => r._field == "value")
```

Each observation has its original measurement time. Crossings use the
separate `nm_crossing` measurement. Missing observations retain their
record and quality with no numeric field. The point tags include a hash of the record ID, which
preserves distinct readings at the same timestamp and allows retry checks
while the records are retained. This schema and the single API process are
sized for the course prototype. Data accepted by the former in-memory API
before upgrading cannot be recovered from InfluxDB.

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
