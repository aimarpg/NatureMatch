# Installation

## Local API and InfluxDB on Docker Desktop

Open Docker Desktop and run the following command from the repository root.
It builds the API image and waits for both services to be healthy.

```bash
docker compose -f deploy/docker/compose.yml up --build --wait
```

- Open `http://127.0.0.1:8000/docs` to try the API.
- Open `http://127.0.0.1:8086` for the InfluxDB UI. The existing local
  setup uses organization `naturematch` and bucket `observations`.

If another process is already using port 8000, set `NM_API_PORT=8001` in
`.env` or prefix the startup command with `NM_API_PORT=8001`. Then use port
8001 for the API in both the browser and the Pi's API URL.

The API currently stores accepted station records in memory. Running
both services through Compose does not add InfluxDB persistence.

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
Keep `CHECK_INFLUX_TOKEN` in your private `.env` for the standalone Python
test. The current API does not use a database token, so Compose does not
pass one to either service. Compose reads `.env` for settings referenced
by the Compose file, such as `NM_API_BIND_ADDRESS`. After changing a Compose
setting, rerun `docker compose up` with the same Compose file to apply it.

### Reading test data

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
