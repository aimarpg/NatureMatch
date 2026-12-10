from datetime import datetime, timezone
from getpass import getpass
import os

from influxdb_client import InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS

URL = "http://127.0.0.1:8086"
ORG = "naturematch"
BUCKET = "observations"

observed_at = datetime.now(timezone.utc)
point = (
    Point("demo_temperature")
    .tag("station_id", "demo-01")
    .tag("quality", "simulated")
    .tag("unit", "C")
    .field("value", 21.5)
    .time(observed_at)
)

query = f'''
from(bucket: "{BUCKET}")
  |> range(start: {observed_at.isoformat()})
  |> filter(fn: (r) => r._measurement == "demo_temperature")
  |> filter(fn: (r) => r.station_id == "demo-01" and r._field == "value")
  |> last()
'''

token = os.getenv("CHECK_INFLUX_TOKEN") or getpass(
    "Paste your InfluxDB token and press Enter: "
)
with InfluxDBClient(url=URL, token=token, org=ORG) as client:
    with client.write_api(write_options=SYNCHRONOUS) as writer:
        writer.write(bucket=BUCKET, record=point)

    print("Sent:", point.to_line_protocol())
    tables = client.query_api().query(query)
    for table in tables:
        for record in table.records:
            print("Read back:", record.get_time(), record.get_value(), record["unit"])