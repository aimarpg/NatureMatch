# Installation

## Local InfluxDB on Docker Desktop

The standalone local database runs as `naturematch-influx` at
`http://127.0.0.1:8086`. Its organization is `naturematch` and its test
bucket is `observations`. Start the existing container with
`docker start naturematch-influx` after opening Docker Desktop.

The named volume `naturematch-influx-volume` is mounted at
`/var/lib/influxdb2` inside the container. Docker Desktop stores volumes
inside its Linux virtual machine. On macOS, **Settings → Resources →
Advanced → Disk image location** shows the location of that VM disk.
`docker volume inspect naturematch-influx-volume` shows the path inside
the VM.

This local instance is managed separately from the InfluxDB and Grafana
stack in [deploy/docker/compose.yml](../deploy/docker/compose.yml), which
also uses port 8086.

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
