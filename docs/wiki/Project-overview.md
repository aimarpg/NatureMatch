# NatureMatch project overview

NatureMatch is a University of Deusto IoT Challenge 2026–27 prototype that helps visitors choose a green space for quiet studying or socialising. Campus garden (`NM-01`) is the current live candidate. The visitor web app and Android app show the reasons and readings behind each recommendation. Grafana shows station history for operators.

## From the entrance to a recommendation

1. **Crossings.** Two ultrasonic sensors cover successive zones in a single-file passage. Starting from a known headcount, the Pi recognises an entry when the outside zone activates first, both zones activate, the inside zone remains active, and both clear. The reverse sequence is an exit. A missed crossing or stale estimate requires a manual recount. A one-entrance test only supports an area-wide estimate if it covers every route into and out of the area.
2. **Environmental readings.** A separate process samples temperature, humidity, light and noise. Each record includes a station ID, UTC timestamp, metric, value, unit and quality. Failed readings have a null value and a quality flag. Light and noise are experimental ADC counts. Occupancy and noise are independent inputs, and the station stores no audio.
3. **Storage and recommendations.** The Pi queues records locally and retries HTTP/JSON uploads with the original IDs after network outages. FastAPI stores them in InfluxDB, and Grafana reads that history. The recommendation API scores places from usable recent readings. The visitor apps check must-haves when presenting suitable results. Access and facilities are currently unverified, so unknowns stay visible.
4. **Voluntary check-in.** Visitors prepare an activity on the Android app and tap the NFC reader. The LCD shows local prompts and welcome or goodbye messages. Visits end at check-out or expiry. Check-ins are stored and displayed separately from occupancy. A tap can be associated with a subsequent same-direction crossing within 20 seconds for aggregate reporting. An anonymous crossing never closes an NFC session.

## Sensors and actuator

The station uses a **Raspberry Pi 5 with a Grove Base Hat**. Verify the module voltage, pinout and Pi 5 driver support before connecting hardware. The current station settings use the following connections. See the [wiring inventory](https://github.com/aimarpg/NatureMatch/blob/HEAD/docs/hardware/pin-inventory.md) for compatibility details.

| Component | Connection | Function |
| --- | --- | --- |
| Grove Ultrasonic Distance Sensor V2.0, A | D5, BCM GPIO 5 | Detects the outside zone |
| Grove Ultrasonic Distance Sensor V2.0, B | D18, BCM GPIO 18 | Detects the inside zone |
| Digital DHT temperature/humidity sensor | D16, BCM GPIO 16 | Measures temperature and humidity. The config selects DHT11. |
| Analog Grove sound sensor | A0, HAT ADC channel 0, I²C address `0x08` | Measures raw sound response |
| Grove Light Sensor V1.2 | A2, HAT ADC channel 2, I²C address `0x08` | Measures raw light response |
| M5Stack Unit RFID 2 (WS1850S), optional | Grove I²C, bus 1, address `0x28` | Receives Android NFC taps |
| Grove 16×2 white-on-blue LCD (JHD1802), actuator | Grove I²C, bus 1, address `0x3E` | Displays local check-in feedback |

D sockets use BCM GPIO numbering. A sockets use the HAT ADC. The reader and display share I²C bus 1 (SDA on BCM 2 and SCL on BCM 3).

## Where the code lives

| Path | Responsibility |
| --- | --- |
| `src/naturematch/station/` | Environmental sampling, crossing detection, NFC sessions, LCD and upload queues |
| `src/naturematch/tools/` | Entrance pipeline entry points, hardware diagnostics and demo publisher |
| `src/naturematch/common/` | Shared data models and configuration |
| `src/naturematch/service/` | FastAPI routes, InfluxDB access, check-in summaries and SQLite accounts |
| `src/naturematch/assessment/` | Activity scoring and explanations |
| `src/naturematch/web/static/` and `android/` | Browser and Android visitor clients |
| `config/`, `deploy/` and `tests/` | Station and scoring settings, Docker/Grafana/systemd deployment and validation checks |

## Installation and validation

Start the API and Grafana on the server, configure the Pi's API URL, then run environmental sampling, the entrance counter and optional NFC reader as separate processes. The [README](https://github.com/aimarpg/NatureMatch/blob/HEAD/README.md) contains the Docker and Pi commands, service controls, API checks and InfluxDB queries. Use the [entrance validation protocol](https://github.com/aimarpg/NatureMatch/blob/HEAD/docs/validation/protocol.md) to compare detected crossings with a manual tally.

The original proposal specifies infrared counting, LED feedback and account-free access. The prototype uses ultrasonic counting and LCD feedback. It also requires login in the visitor apps and can link NFC visits to accounts, privacy changes that await team approval. Software and demo checks are documented in the repository. Calibration, manual count accuracy and the complete physical Pi-to-app flow still need validation.
