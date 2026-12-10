# Installation

## Local API and InfluxDB on Docker Desktop

If you already have the `observations` bucket, create an InfluxDB API token
with read and write permission for that bucket. Grafana uses the same token
to read it. Put it in the ignored `.env` file at the repository root on the
Mac that runs Docker. The Grafana admin password can also be set here.

```dotenv
NM_INFLUX_URL=https://macbook-pro-de-aimar.tail7a6a91.ts.net:8443
NM_INFLUX_ORG=de9ebaea75c2e49b
NM_INFLUX_TOKEN=<paste-the-bucket-token-here>
GRAFANA_INFLUX_URL=https://macbook-pro-de-aimar.tail7a6a91.ts.net:8443
GRAFANA_INFLUX_ORG=de9ebaea75c2e49b
GRAFANA_ADMIN_PASSWORD=<choose-a-strong-local-password>
```

The API defaults to organization `naturematch` and bucket `observations`.
Set `NM_INFLUX_ORG` or `NM_INFLUX_BUCKET` in the same file if yours differ.
Grafana defaults to the InfluxDB endpoint and organization in the supplied
NatureMatch connection link. Override `GRAFANA_INFLUX_URL` and
`GRAFANA_INFLUX_ORG` if your endpoint or organization changes. If Grafana
should read the InfluxDB service in this Compose stack instead, set
`GRAFANA_INFLUX_URL=http://influxdb:8086` and `GRAFANA_INFLUX_ORG` to that
database's organization name or ID. For a new local database, follow the
one-time setup below first. Then run from the repository root with Docker
Desktop running.

The repository-root `.env` uses the supplied remote InfluxDB URL and
organization for both the API and Grafana, so API writes appear in the
dashboard. For a local-only stack, set `NM_INFLUX_URL=http://influxdb:8086`,
`NM_INFLUX_ORG=naturematch`, `GRAFANA_INFLUX_URL=http://influxdb:8086` and
`GRAFANA_INFLUX_ORG=naturematch`. The token needs read and write access for
the API and at least read access for Grafana.

```bash
make stack-up
```

- Open `http://127.0.0.1:8000/docs` to try the API.
- The default stack sends API writes and Grafana reads to the configured
  remote InfluxDB. The optional local InfluxDB is available with the
  `local-influx` Compose profile.
- Open `http://127.0.0.1:3000` for Grafana and sign in with `admin` and the
  configured `GRAFANA_ADMIN_PASSWORD` (default: `admin`). Change the default
  password before sharing access or binding Grafana beyond localhost.
- The provisioned **NatureMatch / Park operations** dashboard charts
  occupancy, temperature, humidity, raw noise/light sensor responses,
  confirmed entrance crossings, and observation quality. Numeric sensor
  panels show station and quality labels; missing observations appear in the
  quality panel even though they have no numeric value. NFC registrations
  are not included or added to occupancy. Sensor response panels are not
  calibrated measurements. Recommendation scores are not charted because
  the current API does not store them in InfluxDB.

If another process is already using port 8000, set `NM_API_PORT=8001` in
`.env` or prefix the startup command with `NM_API_PORT=8001`. Then use port
8001 for the API in both the browser and the Pi's API URL.

The API connects to `http://influxdb:8086` on the Docker network by default;
set `NM_INFLUX_URL` to use another InfluxDB endpoint.
`GET /health` checks that the API can read its configured bucket. The
API acknowledges uploads after InfluxDB confirms the write, and returns
HTTP 503 when storage is unavailable. The Pi keeps its existing API URL
and retries queued batches. The API needs a token with read and write
permission for its bucket; Grafana needs read permission.
Grafana connects to `GRAFANA_INFLUX_URL` using the provisioned Flux data
source. Grafana state is kept in the `grafana-data` volume; data-source and
dashboard definitions are provisioned from `deploy/docker/grafana/`.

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
On a new machine, create the volume and start just the local InfluxDB profile.

```bash
docker volume create naturematch-influx-volume
docker compose --env-file .env --profile local-influx -f deploy/docker/compose.yml up -d influxdb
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
`NM_INFLUX_TOKEN` to the API and Grafana containers. After changing it, rerun
the services with the repository-root `.env` explicitly:

```bash
docker compose --env-file .env -f deploy/docker/compose.yml up -d --force-recreate api grafana
```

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

### Verify API-to-Grafana flow

The check below sends clearly identified demo records through the API into
the configured InfluxDB bucket, reads them back through the API, and checks
the corresponding Flux data in Grafana. It covers a simulated normal
reading, a stale reading, a missing reading with a null value, an
experimental reading, occupancy and a separate entrance event. It does not
use or identify physical visitors. The demo records remain in the bucket;
their station ID starts with `grafana-verification-`.

Start the stack with `make stack-up`, then run this from the repository root
on macOS:

```bash
RUN_ID=$(date -u +%Y%m%dT%H%M%SZ)
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
STALE=$(date -u -v-20M +%Y-%m-%dT%H:%M:%SZ)
STATION="grafana-verification-${RUN_ID}"

curl -fsS http://127.0.0.1:8000/batches \
  -H 'Content-Type: application/json' \
  --data-binary @- <<JSON
{
  "events": [
    {"id":"${RUN_ID}-entry","station_id":"${STATION}","direction":"in","ts":"${NOW}"}
  ],
  "observations": [
    {"id":"${RUN_ID}-temperature","station_id":"${STATION}","metric":"temperature","value":21.5,"unit":"C","ts":"${NOW}","quality":"simulated"},
    {"id":"${RUN_ID}-humidity-stale","station_id":"${STATION}","metric":"humidity","value":55,"unit":"%","ts":"${STALE}","quality":"stale"},
    {"id":"${RUN_ID}-light-missing","station_id":"${STATION}","metric":"light","value":null,"unit":"ADC counts","ts":"${NOW}","quality":"missing"},
    {"id":"${RUN_ID}-noise-experimental","station_id":"${STATION}","metric":"noise","value":1234,"unit":"ADC counts","ts":"${NOW}","quality":"experimental"},
    {"id":"${RUN_ID}-occupancy","station_id":"${STATION}","metric":"occupancy","value":1,"unit":"people","ts":"${NOW}","quality":"simulated"}
  ]
}
JSON

curl -fsS "http://127.0.0.1:8000/stations/${STATION}/latest"
curl -fsS "http://127.0.0.1:8000/stations/${STATION}/crossings"
```

The batch receipt should report five accepted observations and one accepted
event. The API readbacks should show the `missing` light value as `null`, and
the humidity, noise and simulated records with their respective quality
statuses. For a direct InfluxDB check, open **Data Explorer → Script Editor**
and run the query below, replacing the station ID with the value printed by
`echo "$STATION"`:

```flux
from(bucket: "observations")
  |> range(start: -1h)
  |> filter(fn: (r) => r._measurement == "nm_observation" and r.station_id == "grafana-verification-REPLACE")
  |> filter(fn: (r) => r._field == "record" or r._field == "value")
  |> keep(columns: ["_time", "_field", "_value", "station_id", "metric", "quality", "unit"])
```

Open the **NatureMatch / Park operations** dashboard at
`http://127.0.0.1:3000`, keep the time range within the last hour, and refresh.
The demo station should appear in the temperature, humidity, noise, light,
occupancy, crossings and observation-quality panels. The missing light
reading appears in the quality panel but has no numeric series. A successful
API receipt and readback plus the matching Influx rows and Grafana series
verify the path end to end.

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
