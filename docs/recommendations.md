# Activity recommendations

The API assesses every registered place using its station's latest occupancy,
sound, light, temperature and humidity observations. The live registry currently
has one monitored candidate, Campus garden (`NM-01`). The two-place demo uses
simulated measurements for both candidates. The API scores quiet studying and
socialising. The other four activities keep their web and NFC IDs and need
scoring curves before the API can rank places for them.

Since 10 December 2026 the web page (`app.js`, `liveAssess()`) and the Android app
(`Recommendations.parseLive()`, `HomeActivity`) show this endpoint's result: the place in
`recommended_place_id` as the top pick (none when no place reaches `minimum_score`), every
assessment in score order with its reasons and the observation behind each factor, and "not
available yet" when the API answers 422 for an activity without curves. Both show light and
noise as raw ADC levels. Access is `unknown` for every API place, so the clients put places under
"Not known yet" when the visitor switches on a must-have.

## Compare the live Campus garden with a simulated Green plaza

Campus garden (`NM-01`) uses only real observations from the MVP Pi. Green plaza
(`NM-02`) represents a place without installed sensors and uses only simulated
observations. Its fixture assumes 14 people, sound at 850 and light at 800 raw
ADC counts, 22 °C and 52% relative humidity. These inputs illustrate how the
rules rank an assumed scenario. Any conclusions about the actual plaza need
measurements there.

Rebuild the API on its Docker host with `make stack-up` after updating its
checkout. Keep the Pi station running with a reconciled occupancy estimate.
Open the regular visitor page at `/index.html` to see both places ranked when
you select Quiet study or Socialising. Green plaza carries a **Simulated readings**
label, including when it has the highest score. Use the `?demo=1` page for the
separate fully simulated example.

From the repository root, use the same `API_URL` as the Pi to publish and inspect
the underlying scores:

```bash
source ~/.config/naturematch/station.env
.venv/bin/python -m naturematch.tools.publish_recommendation_demo --station-id NM-02

for activity in quiet_studying socialising; do
  curl -fsS "$API_URL/recommendations?activity=$activity&comparison=true" |
    jq '{activity, recommended_place_id, assessments: [.assessments[] |
      {station_id, name, simulated, provisional, score, status, reasons}]}'
done
```

The publisher reads `API_URL` from the environment or `~/.config/naturematch/station.env`.
It also accepts an explicit `--api-url https://…` override. The `curl` commands
need `API_URL` set in the current shell.

Publish fresh `NM-02` readings before a comparison because its environmental
readings expire after two minutes. In comparison mode, a place with stale
occupancy can receive a provisional score when all other required readings
are usable. The score excludes occupancy and rescales the remaining weights.
This changes which factors contribute to that place's score, so use the
reasons when comparing it with a full score. Missing occupancy or other
unusable required readings still give `insufficient_data`. The default
recommendation API requires usable occupancy, and the web page explicitly
requests comparison mode. The fully simulated `demo=true` API mode is
available separately.

## Run the two-place demo

Start the updated API with the [existing Compose setup](installation.md#local-api-and-influxdb-on-docker-desktop).
For a local software demo, you can instead start it from the repository root in
the project Python environment, without setting `NM_INFLUX_URL`:

```bash
PYTHONPATH=src python -m uvicorn naturematch.service.api.app:app --host 127.0.0.1 --port 8000
```

On the real Pi, run the campus publisher from the repository root in its project
Python environment. Replace the example URL with the server address the Pi
already uses. Use plain HTTP only on the controlled test network.

```bash
PYTHONPATH=src python -m naturematch.tools.publish_recommendation_demo \
  --api-url http://192.168.10.20:8000 --station-id demo-campus
```

On the API host, publish the simulated plaza:

```bash
PYTHONPATH=src python -m naturematch.tools.publish_recommendation_demo \
  --api-url http://127.0.0.1:8000 --station-id demo-plaza
```

For a one-computer demo, run both publishers on the API host using its loopback
URL. The same publisher generates fresh timestamps and unique observation IDs
every time and sends the five simulated observations through the normal
`POST /batches` endpoint. The Pi demonstrates transport in the two-device demo.
Both publishers use synthetic values and run without connected sensors.

Within two minutes of publishing both sets of readings, open the Recommendations
section in Swagger or run these requests from the API host:

```bash
curl -fsS 'http://127.0.0.1:8000/recommendations?activity=quiet_studying&demo=true'
curl -fsS 'http://127.0.0.1:8000/recommendations?activity=socialising&demo=true'
```

| Activity | Campus garden score | Green plaza score | Recommendation |
| --- | ---: | ---: | --- |
| Quiet studying | 100 | 47.32 | Campus garden |
| Socialising | 64 | 100 | Green plaza |

Both fixtures use the same light, temperature and humidity. The garden reports
2 people and 100 raw sound counts, while the plaza reports 14 people and 850.
For quiet studying, the differences matter because low sound and low occupancy
have high weights. For socialising, the moderate occupancy of the plaza is a
better match. Scores describe the configured activity fit on a 0–100 scale.

## How the API scores places

1. FastAPI loads [places](../config/places.yaml) and
   [profiles](../config/activity_profiles.yaml) at startup. Run from the
   repository root or set `NM_RECOMMENDATION_CONFIG_DIR` to the directory
   containing both YAML files. The Compose image includes the default files.
2. The route chooses the live registry entries by default. With `demo=true`,
   it chooses the demo entries and accepts only observations marked
   `simulated`. The two groups use distinct station IDs. The live route
   excludes simulated observations, including any sent to a live ID.
3. For each distinct station ID, the API reads the newest observation per
   metric from the configured record store. It checks the unit, value,
   timestamp and quality. Environmental readings expire after 2 minutes and
   occupancy after 10 minutes. A station using the updated counter sends a
   fresh occupancy snapshot every minute while paired samples continue, plus
   snapshots at startup, crossings and the first stale transition. A counter
   that requires reconciliation continues to report stale quality.
4. Each rule has a weight and four points describing the outer bounds and the
   preferred range. A reading inside the preferred range gets full credit.
   Outside that range, credit declines linearly toward zero at the outer
   bounds. The weighted average across the required readings gives the
   activity score. The initial weights, curves, age limits and 60-point
   threshold are provisional. Raw sound and light scores depend on comparable
   sensor setups, and occupancy describes only the monitored area. NFC
   check-ins never enter the calculation.
5. The response includes all assessments, ordered by score with unscored
   places last. Place ID breaks a tie. A missing, stale or otherwise unusable
   required reading leaves the place unscored. `recommended_place_id` is null
   if no candidate clears the threshold. Each factor includes the original
   observation and the API's assessment of whether it could be used.

To assess the live Campus garden, omit `demo=true` and use the usual Pi
acquisition and counter commands under the same live station ID. Adding another
live candidate requires a place registry entry and normal observations under
its station ID. Rebuild the Compose API image after changing its bundled YAML.

## Accessibility

Every result currently reports accessibility as `unknown`. The ranking uses
station readings. For future accessibility enrichment, OpenStreetMap supports
wheelchair tags on mapped entrances, and GeoBilbao links to municipal open
geographic datasets. Check coverage for the specific entrance and its approach
paths before treating public records as evidence of a step-free route.
[OpenStreetMap entrance tags](https://wiki.openstreetmap.org/wiki/Key:entrance#Accessibility_combinations)
· [GeoBilbao](https://datos.gob.es/es/aplicaciones/geobilbao)
