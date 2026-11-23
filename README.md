# CarpeDiem

Boat data collection & (eventually) display app. Python port of the
ESP32-S3 Arduino sketch `CarpeDiem_v4_5`, targeting a Raspberry Pi 4.

Collects Victron Cerbo GX data (Modbus TCP + MQTT), Teltonika Blue Puck
BLE temperature/humidity sensors, and own-ship + nearby-vessel AIS data
from an em-trak B954, into one shared in-memory data store. A display
layer (the Waveshare e-Paper board, or whatever the "magedok" screen turns
out to be) reads from that store - not built yet, this port is the data
layer it will sit on top of.

See `PORTING_NOTES.md` for a full list of what changed (and why) versus
the original Arduino sketches, including two real bugs that got fixed
along the way.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env: Cerbo GX IP, MQTT/VRM portal ID, em-trak IP, AISstream.io key, ...
```

## Running

```bash
python -m carpediem.main
```

Ctrl-C (or SIGTERM) shuts everything down cleanly.

### Developing away from the boat: `CARPEDIEM_DO_FAKE`

Set `CARPEDIEM_DO_FAKE=true` in `.env` (the default) and every
boat-dependent subsystem - Modbus, MQTT, BLE, AIS - is skipped entirely,
and the shared data store is populated with fixed fake values instead.
This is the direct equivalent of the sketch's `DoFake` global: it's how
you work on the screen/data layer at home with no hardware attached.

Set it to `false` on the Pi once it's actually on the boat's network.

**Changing fake values while it runs.** In a second terminal on the Pi (same
venv as the app):

```
python -m scripts.set_fake_value
```

It asks for a field name (any part of it - e.g. `soc` - then pick from the
matches) and a new value (`15`, `12.5`, `true`, `null`, or plain text), shows
the change, and asks again. Or in one shot: `python -m scripts.set_fake_value
"Battery SOC (%)" 15`; `--list` shows what you've changed and `--reset FIELD` /
`--reset-all` puts values back to their original fake value. Every screen (the
Pi's, the iPhone app, the e-ink board) sees the change. A changed value stays
put even against things that normally overwrite fake values (the wind
calculation, Wunderground). Restarting the app resets everything too.

How it works: the fake table lives inside the running app, so the script goes
through the app's web server (`POST/DELETE /api/fake`). That is refused unless
`CARPEDIEM_DO_FAKE=true`, so it can never alter real boat data, and refused
from any address but the Pi itself, since the API has no login.

Individual subsystems can also be toggled independently
(`CARPEDIEM_DO_MODBUS`, `CARPEDIEM_DO_MQTT`, `CARPEDIEM_DO_BLE`,
`CARPEDIEM_DO_AIS`) when `CARPEDIEM_DO_FAKE=false` - e.g. to test just the
AIS piece without also needing the Cerbo reachable.

## Module map

```
carpediem/
  config.py            - all settings, loaded from .env / environment variables
  logging_setup.py      - rotating log file + console output, replaces the
                           sketch's hand-rolled SD-card logger entirely
  display_data.py       - the shared data store (port of DisplayInfo[] /
                           UpdateDisplayTable())
  fake_data.py           - DoFake's fixed dataset (port of SetFakeData())
  modbus_client.py       - Victron Cerbo GX via Modbus TCP (pymodbus)
  mqtt_client.py         - Venus OS / VRM MQTT (paho-mqtt)
  ble_client.py           - Teltonika Blue Puck BLE scanning (bleak)
  ring_client.py          - Ring camera battery levels (ring-doorbell)
  wunderground_client.py    - Bresser 7-in-1 weather station readings, via
                               Weather Underground's PWS API
  bresser_rtl_client.py      - same Bresser readings, decoded directly from
                                its own 868MHz broadcast via rtl_433 instead
  rtc.py                  - optional DS3231 RTC support (off by default -
                             the Pi's own NTP-synced clock is normally enough)
  matrix_display.py       - optional MAX7219 LED matrix status display
                             (off by default - superseded by the e-paper screen)
  status_monitor.py        - aggregates every subsystem's health into the
                              matrix's heart-vs-status-dots decision
  wifi_monitor.py           - real WiFi/network connectivity check, for the
                              matrix's "WiFi" status dot
  ups_monitor.py           - optional Geekworm X-UPS PLD (Power Loss
                              Detection) shutdown monitor (off by default)
  web_server.py            - read-only JSON data API on the boat's LAN
                              (Arduino/e-ink display, phone live camera)
  publisher.py              - pushes the data to the remote store the phone
                              app reads (see "Data store" below)
  api_payloads.py            - the JSON shared by web_server.py and publisher.py
  sensors/
    bme280_sensor.py          - optional SparkFun SEN-15440 BME280 temp/
                                 humidity/pressure sensor over I2C (off by
                                 default) - feeds the matrix's Weather dot
    bno055_sensor.py          - optional Adafruit BNO055 orientation sensor
                                 over I2C (off by default) - boat roll/pitch
                                 for the Qt HMI's Attitude page
  ais/
    nmea.py                - own-ship GPS ($..RMC/$..GGA) + $AIALR alarm parsing
    decoder.py              - AIS 6-bit payload decoding (position + name)
    vessel_tracker.py        - nearby-vessel table, distance/bearing, range filter
    emtrak_reader.py          - TCP connection to the em-trak, sentence dispatch
    aisstream_client.py        - AISstream.io WebSocket client (vessel names)
    service.py                  - ties the above into the asyncio tasks main.py runs
  main.py                  - entry point (replaces setup()/loop())
```

## Bluetooth (BLE) sensors

`ble_client.py` scans for the Teltonika Blue Pucks in bursts rather than
continuously: it opens the Bluetooth radio for `BLE_SCAN_WINDOW_SECONDS`
(default 60s - long enough to hear from every known puck at least once,
they advertise every few seconds) and then closes it again until the next
cycle. `BLE` is 1 while a scan window is open (or just completed), 0 if
the radio failed to start.

The gap between scans is speed-adaptive rather than a single fixed
interval, to save house-battery power at rest without going stale while
underway: above `BLE_MOVING_SPEED_THRESHOLD` km/h (default 1 - i.e. the
`Speed` display field, so real GPS/AIS speed, or `fake_data.py`'s value in
fake mode) it polls every `BLE_MOVING_POLL_INTERVAL_SECONDS` (default
300s / 5 min); at or below that threshold - including before the first
GPS/AIS fix, when `Speed` is still unknown - it polls only every
`BLE_STATIONARY_POLL_INTERVAL_SECONDS` (default 21600s / 6 hours).

## Ring cameras

`ring_client.py` polls Ring's cloud API every `RING_POLL_INTERVAL_SECONDS`
(default 600s / 10 min) for the battery level of the 4 cameras named in
`RING_CAM_SALON_NAME`/`RING_CAM_BAKBOORD_NAME`/`RING_CAM_STUURBOORD_NAME`/
`RING_CAM_CONSOLE_NAME` (must match the names shown in the Ring app
exactly), writing them to the `RingBatterySalon`/`RingBatteryBakboord`/
`RingBatteryStuurboord`/`RingBatteryConsole` display fields, plus each
camera's `"online"`/`"offline"` connection status to
`RingConnectionSalon`/`RingConnectionBakboord`/`RingConnectionStuurboord`/
`RingConnectionConsole`. Console is a wired Pan-Tilt cam - Ring's API
still reports a `battery_life` for it (pinned at 100, no real cell behind
it), so that field gets populated like the others even though it's
meaningless for this camera. `Cam` is 1 while the last poll succeeded, 0
if the API is unreachable or auth has failed.

Setting `RING_FETCH_SNAPSHOTS=true` also fetches a still JPEG per camera
each poll, written to `RING_SNAPSHOT_DIR` (default `./ring_snapshots`) as
`<key>.jpg` (e.g. `salon.jpg` - see `ring_client.py`'s `snapshot_key()`).
This is the Cam page's "level 2": basic battery/connection info always
shows, and each camera's tile additionally shows its latest snapshot when
one exists on disk. Off by default since a boat's internet connection is
often metered and a JPEG per camera every poll is far more data than the
battery/connection poll alone.

Ring has no official public API, so this uses the same unofficial,
reverse-engineered client ([ring-doorbell](https://github.com/tchellomello/python-ring-doorbell))
Home Assistant's Ring integration is built on - it can break if Ring
changes their backend, and can be rate-limited/locked out by polling too
aggressively, so don't lower the poll interval much below the default.

`ring_client.py` runs unattended and only ever reads a cached refresh
token - it can't prompt for a password or a 2FA code. Authenticate once,
by hand, before starting the app for the first time (or whenever
`ring_token.cache` is deleted or Ring revokes it):

```
python -m scripts.ring_auth_setup
```

That prompts for your Ring username/password (or reads `RING_USERNAME`/
`RING_PASSWORD` from `.env` if set) and, if required, a 2FA code, then
caches the resulting token to `RING_TOKEN_FILE` (default
`./ring_token.cache`, git-ignored - never commit it).

### Camera feeds over the web API

`web_server.py` exposes the Cam page's two tiers over HTTP so the iPhone
app can show them too, without needing a WebRTC stack on the phone:

- `GET /api/cam/<name>/snapshot.jpg` - the disk file `RING_FETCH_SNAPSHOTS`
  writes (404 if that's off, or none has arrived yet). `<name>` is the Ring
  device name, e.g. `Salon`.
- `GET /api/cam/<name>/live.jpg` - starts (or reuses) a real-time WebRTC
  Live View session for that camera and returns its latest frame as a
  JPEG. A client polls this a couple of times a second for a "live" feel;
  the Pi automatically stops the session again once nothing has polled it
  for about 12 seconds, so leaving the app's Cam tab doesn't leave a video
  decode running in the background. Needs `pip install aiortc Pillow`
  (both optional - see `requirements.txt`) and a cached Ring token, same
  as the Qt Cam page's own Live View.

Both routes are covered by `WEBSERVER_API_KEY` like the rest of `/api/`.

## Bresser weather station (Weather Underground or local RTL-SDR)

The boat's Bresser 7-in-1 weather station's readings can come from either
of two independent sources - pick one via the feature flags below (running
both at once is harmless, just redundant: whichever last wrote a reading
wins). A third option, reading back a ProWeatherLive public station page
over HTTPS, was tried first and removed - this station's ProWeatherLive
setup was never reliable enough to depend on.

Both sources feed the same `Bresser*` display fields the HMI weather page
already reads (`BresserTemperature`, `BresserHumidity`,
`BresserWindDirection`, `BresserWindAverageSpeed`, `BresserWindGustSpeed`,
`BresserRainfall`, `BresserLightIntensity`, `BresserUVindex`,
`BresserSensorBatteryStatus`), plus the top bar's "WX" indicator (the
`Weather` field - not to be confused with the status matrix's separate
combined `Weather` slot for the BME280/RTL-SDR pair, see "Status matrix"
above).

**Weather Underground** (`CARPEDIEM_DO_WUNDERGROUND=true`, forced *on*
under `CARPEDIEM_DO_FAKE` - a plain internet API call, reachable from
anywhere with a connection, unlike RTL-SDR below): `wunderground_client.py`
polls Weather Underground's PWS API. Needs the Bresser gateway/app to
already be uploading to Weather Underground (most WiFi weather station
gateways, including Bresser's, support this alongside whatever else
they're already sending to - check the gateway/app's upload settings)
plus a free API key from your Wunderground account (Member Settings ->
API Keys). Set `WUNDERGROUND_STATION_ID` (the PWS ID assigned when you
registered the station, e.g. `KXXTOWN123`) and `WUNDERGROUND_API_KEY` in
`.env` - leave either empty to skip. The API doesn't expose per-sensor
battery status, so `BresserSensorBatteryStatus` isn't populated by this
client.

**Local RTL-SDR** (`CARPEDIEM_USE_BRESSER_RTL=true`, *forced off* under
`CARPEDIEM_DO_FAKE` - unlike the BME280/UPS monitor/matrix, RTL reception
only works within range of the boat's own antenna, so it's not
meaningfully testable away from the boat the way those are; `CARPEDIEM_DO_WUNDERGROUND`
is forced *on* instead, so there's still real weather data to look at from
anywhere with internet, e.g. developing at home): `bresser_rtl_client.py` runs the
`rtl_433` binary (`sudo apt install rtl-433`) against an RTL-SDR dongle +
antenna and decodes the station's own 868.3MHz FSK broadcast directly, no
internet/cloud account needed. See scripts/rtl433_sniff.py (the throwaway
diagnostic this is based on) for confirming the dongle/antenna/rtl_433
install work at all before relying on this. Optionally set
`BRESSER_RTL_STATION_ID` (rtl_433's decoded `id` field for *this* station)
if you're ever docked near another identical-model Bresser 7-in-1 and want
to make sure its broadcast never gets mistaken for your own.

### Wind direction recalibration

The Bresser 7-in-1 isn't designed for a moving platform: its wind vane has
no internal compass, and is rigidly bolted to the hull rather than a
compass-stabilized masthead unit. It was calibrated once while moored,
with the boat sitting at `WIND_CALIBRATION_COURSE_DEG` (default `259`,
CDPI1's own mooring heading) - at that moment its raw `BresserWindDirection`
reading was aligned to the TRUE wind direction. Since the vane rotates
with the boat afterwards, that raw reading silently drifts by however far
the current course has swung away from that calibration heading, so
`wind_calibration.py` derives two corrected readings every 5s from
`BresserWindDirection` + `Course` (real or fake - it runs unconditionally,
not gated by any feature flag):

- `WindspeedCalculatedRecalibrated`: the TRUE (absolute/compass) wind
  direction right now, valid at any course.
- `WindspeedCalculatedAsExperienced`: where the wind is coming from
  relative to the boat's own current bow/heading - the Weather page's
  "RELATIVE TO COURSE" wind circle. Algebraically this one turns out to be
  independent of the live course (a hull-fixed vane's raw reading is
  already bow-relative at every instant except for the one fixed
  calibration-time offset) - not a bug if it doesn't visibly move when
  Course changes but the wind itself hasn't.

Only change `WIND_CALIBRATION_COURSE_DEG` if the sensor gets physically
remounted (necessarily while moored, reading the boat's course at that
moment) - it's a one-time installation constant, not something to tune
per-session.

## Next bridge/lock (Main page banner)

`vaarweg_client.py` polls Rijkswaterstaat's public "Blauwe Golf,
Verbindend" REST API (`https://api.vaarweginformatie.nl/bgv/information/`
- no API key needed) every `VAARWEG_POLL_INTERVAL_SECONDS` (default 30s)
to find the nearest bridge or lock ahead of the boat's current position
and course, writing a one-line summary (name, VHF/phone contact,
distance) to the `NextObject` display field, or `None` when there's no
position/course fix or nothing found within range. Its live status
(`OPEN`/`CLOSED`/`OPENING`/`CLOSING`/`BLOCKED`, or a lock's equivalent)
goes to a separate `NextObjectStatus` field instead of into that text -
the Main page banner shows it as a colored status dot (green = open, red
= blocked, amber = opening/closing/locking, no special color for closed)
so a long bridge name plus a long status string never has to fight for
banner space.

"Ahead" means within `VAARWEG_AHEAD_HALF_ANGLE_DEG` (default 90°, i.e.
the whole forward half - matches the same ahead/behind convention the
Main page's AIS radar already uses) of the current course, and within
range - a search radius that's at least `VAARWEG_MIN_RANGE_KM` (default
3 km) but grows with speed (`VAARWEG_LOOKAHEAD_MINUTES`, default 30 -
however far the boat would travel at its current speed in that time), so
a faster boat looks further ahead. Bridges are re-queried each poll
within a bounding box around the current position (the API can't
geofilter any other way); the ~50 locks nationwide have no geofilter at
all, so that list is fetched in full once and cached
(`VAARWEG_LOCKS_CACHE_SECONDS`, default 600) since locks don't move.

Position/course/speed come from the `Lat`/`Lng`/`Course`/`Speed` display
fields (real GPS/AIS fix, or `fake_data.py`'s illustrative values in fake
mode) - this is deliberately **not** disabled by `CARPEDIEM_DO_FAKE`
(unlike most other real-network clients), since it's a real lookup
against a real government API cross-referenced against whatever position
is current, so it stays testable without actually being underway.

The banner also appends the operator's VHF channel (e.g. `VHF 22`), or
their phone number (`TEL 070-4417731`) when no VHF channel is published
for that bridge/lock - common for smaller, phone-operated crossings.
Neither is in the live BGV API at all; both come from Rijkswaterstaat's
"Bedieningstijden van sluizen en bruggen" PDF, extracted once into
`carpediem/data/vaarweg_contacts.json` by
`scripts/build_vaarweg_contacts.py` (needs poppler's `pdftotext`, dev
machine only - not a runtime dependency). Re-run that script and commit
the updated JSON whenever you download a newer PDF from
[vaarweginformatie.nl's downloads page](https://www.vaarweginformatie.nl/frp/page/downloads);
until then the file just doesn't grow more entries, it doesn't go stale
in a way that breaks anything.

The live BGV bounding-box query only lists ~400 bridges (those with a
live status feed), so small crossings such as Pier-Christiaanbrug at
Echtenerbrug would never be found by it. To cover them, the full
Rijkswaterstaat bridge list (~6600 bridges, same ISRS codes) is extracted
into `carpediem/data/vaarweg_bridges.json` by
`python -m scripts.build_vaarweg_bridges` (plain HTTP download, no extra
dependencies) and merged with the live results. Re-run it every few
months; such bridges show distance and contact but no live status.

A bridge's vertical clearance - the height that actually decides whether
you need it to open at all - is read from the live API's
`bridgeDetails.bridgeOpenings[].heightClosed` (a bridge can have several
separately-operable openings; the tallest one's `heightClosed` is what
gets reported, since you'd pick that one) into `NextObjectClearanceM`,
appended to the banner text as e.g. `3.2 M` when present. In practice
RWS marks this field optional and, as of this writing, doesn't actually
publish it for any bridge nationwide (checked all ~400+ live) - so this
mostly stays `None` today, but the code picks it up automatically the day
that changes, at no extra cost. A static per-bridge height table does
exist in RWS's "Vaarwegen" publication, but it's organized by waterway
and river-km marker rather than by name or ISRS code, so matching it to
live API results would need unreliable fuzzy name-matching - not
attempted here.

## GPX track log

`gpx_logger.py` records one GPX track file per run of the app, from
startup to shutdown, so a trip can be replayed later in any GPX-compatible
chartplotter, phone app, or web tool. Every `GPX_POLL_INTERVAL_SECONDS`
(default 15s) it appends the current `Lat`/`Lng` as a track point (real
GPS/AIS fix, or `fake_data.py`'s value in fake mode - like `vaarweg`
above, this is deliberately **not** disabled by `CARPEDIEM_DO_FAKE`, so
both the file-writing and the geocoding call below stay testable at a
desk); the file is written to `GPX_OUTPUT_DIR` (default `./gpx_tracks`,
git-ignored) on shutdown, or skipped entirely if the run never got a
single fix (`GPX_MIN_POINTS_TO_WRITE`, default 1). Every
`GPX_FLUSH_INTERVAL_SECONDS` (default 120, 0 = off) the track is also
checkpointed to `carpe diem_<date>_<start>_inprogress.gpx`; a clean
shutdown replaces it with the properly named file, while after a power cut
the checkpoint is what's left (a complete GPX - just rename it).

Filenames follow the user's own convention:

    carpe diem_<YYYYMMDD>_<start HHMMSS>-<end HHMMSS>_<nearest city>.gpx
    carpe diem_20260913_143201-161045_Leiden.gpx

The date/start/end time are local (matching the rest of the app's clock
display), while the track points inside the file use UTC timestamps (GPX's
own spec convention, for compatibility with other tools). The nearest
city comes from one reverse-geocode lookup against OpenStreetMap's free
Nominatim API (no key needed - `GPX_REVERSE_GEOCODE_URL` if that ever
needs pointing elsewhere), done once against the run's first fix; if that
lookup fails (no internet yet, Nominatim unreachable, or no city/town/
village in the result) the file is still written, just without a city in
the name.

## Status matrix (MAX7219)

When `CARPEDIEM_USE_MATRIX=true`, the matrix shows a heart whenever every
tracked subsystem is healthy, and switches to a grid of status dots the
moment one or more aren't - one dot per subsystem, using rows 1 and 2 of
the 8x8 grid (row 1 = columns 1-8, row 2 = columns 9-10):

| Row | Col | Subsystem |
|---|---|---|
| 1 | 1 | Fake mode (lit whenever `CARPEDIEM_DO_FAKE=true`) |
| 1 | 2 | WiFi (`wifi_monitor.py`) |
| 1 | 3 | Modbus (Victron Cerbo GX) |
| 1 | 4 | MQTT (Venus OS/VRM) |
| 1 | 5 | BLE (Teltonika Blue Puck) |
| 1 | 6 | AIS (em-trak B954) |
| 1 | 7 | AISstream.io API |
| 1 | 8 | Ring API |
| 2 | 9 | Weather - combined BME280 (see "BME280 environment sensor" below) + RTL-SDR/rtl_433 (see "Bresser weather station" above) |
| 2 | 10 | WebServer - read-only data API (see "Web server (data API)" below) |

The Weather dot covers two separate peripherals in one matrix slot: the
BME280 and the RTL-SDR/rtl_433 receiver. They still report through their
own separate display fields (`Weather280`/`Weather433`) - only the matrix
representation is merged, and only whichever of the two is actually
enabled (`CARPEDIEM_USE_BME280`/`CARPEDIEM_USE_BRESSER_RTL`) counts towards
it (see `status_monitor.py`'s `_weather_ok()`).

In fake mode, only WiFi gets a real check - all the boat-dependent
subsystems are simulated, so a heart just means "WiFi is up". Outside fake
mode, a subsystem you've deliberately turned off (e.g.
`CARPEDIEM_DO_RING=false`, `CARPEDIEM_USE_BME280=false`,
`CARPEDIEM_USE_BRESSER_RTL=false`, or `CARPEDIEM_USE_WEBSERVER=false`)
never blocks the heart or lights its dot - see `status_monitor.py` for the
exact rules.

Startup order matters here: the matrix comes up right after
logging/clock, before WiFi is checked, before any boat-network subsystem
is started - see `main.py`'s `run()`.

LED brightness is set once at startup from `CARPEDIEM_MATRIX_BRIGHTNESS_PERCENT`
(0-100, default 50).

## UPS power-loss shutdown

A Geekworm X-UPS's PLD (Power Loss Detection) pin is wired to GPIO23
(physical pin 16) with a blue wire (not to be confused with the blue SDA
wire on pin 3 for the I2C sensors). When mains power is lost and the UPS switches to
battery, it drives that pin to its active level; `ups_monitor.py` treats
that as "shut down now" - there's no way to read remaining battery
capacity from the Pi side, so any power loss is treated as urgent.

### Cutting and restoring the UPS output (SW header)

A halted Pi 4 can't switch off its own 5V, and the UPS keeps supplying it
after `shutdown -h now`, so the Pi would never reboot when mains returns. The
fix is to make the UPS cut its own output after the Pi has halted, and to
"press its button" again when mains comes back. Both use the UPS's second
header (5VO / GND / GND / SW), whose SW pin mirrors the onboard push button
(grounded briefly = short press = on; held 3 s or more = off). Needs two
changes on the UPS board and Pi:

- **Remove the AL_ON (always-on) jumper.** With it set, the button/SW input is
  ignored in every state (tested, on battery too), so neither circuit below
  would do anything.
- **Cut (Pi -> UPS):** the orange wire runs from GPIO26 (physical pin 37,
  active high) through a ~1k ohm resistor to the base of a small NPN
  transistor (2N2222/BC547). Emitter -> UPS GND, collector -> UPS SW. A
  `config.txt` line makes the kernel drive GPIO26 high at the very end of a
  halt and leave it there, which looks like a long press, so the UPS cuts its
  output (nothing in `ups_monitor.py` drives this pin):

  ```
  dtoverlay=gpio-poweroff,gpio_pin=26,active_low=0
  ```

  Check the polarity before trusting it: with the wrong one, the pin idles in
  the "pressed" state while the Pi is running.
- **Restore (boat 12V -> UPS):** the Pi is dead by then, so this can't be
  software. As built, it is a small chain powered from the boat's switched
  12V (the dashboard switch), with the blocks labelled A-D in the photo:
  - **A** - terminal block that splits the switched 12V to the UPS and to B.
  - **B** - 12V timer/relay module, set to mode **F2**. Its pot is at 0.1 s,
    but the relay still stayed closed longer than that, so the UPS read it as
    a long press ("off") instead of a short one ("on").
  - **C** - the fix: relay COM -> 2.2 uF capacitor -> UPS SW, with relay NO ->
    UPS GND and a 1 Mohm bleeder resistor across the capacitor (capacitor +
    on the SW side). The capacitor turns the relay closing into one short
    pulse on SW, however long the relay stays closed, which powers the UPS
    and so the Pi back on.
  - **D** - the transistor board for the cut path above.

  The cable to the UPS's SW header has GND on the **white** wire, not black.
  Both circuits share the UPS GND and each only pulls SW low (neither drives it
  high). With the Pi off, the display goes into power save and draws about
  0.4 W. Pulsing the display's own power button to switch it fully off is not
  implemented.

Enable it with `CARPEDIEM_USE_UPS_MONITOR=true` (off by default, and
forced off under `CARPEDIEM_DO_FAKE`, same as the RTC/matrix). On
trigger it logs `UPS PLD signal received: external power lost, shutting
down` and runs `scripts/pld_shutdown.sh`, which:

1. Best-effort blanks the Pi's HDMI output (`vcgencmd display_power 0`)
   so the Magedok display gets a "no signal" it can react to - most small
   HDMI monitors auto power off on signal loss, but there's no separate
   control line to force a screen that ignores it to actually switch off.
2. Shuts the Pi down (`shutdown -h now`).

Both of those need passwordless sudo - see the comment at the top of
`scripts/pld_shutdown.sh` for the exact `/etc/sudoers.d` entry. Needs
`gpiozero` (`pip install gpiozero`, already in requirements.txt) and, if
your UPS drives PLD low instead of high on power loss, flip
`UPS_PLD_ACTIVE_HIGH=false` in `.env`.

## BME280 environment sensor (I2C)

A SparkFun SEN-15440 BME280 breakout (temperature/humidity/barometric
pressure) reads over I2C bus 1, the Pi's default. Wiring:

| BME280 pin | Raspberry Pi pin |
|---|---|
| VCC | Pin 1 (3.3V) |
| GND | Pin 6 (GND) |
| SDA | Pin 3 (GPIO2 / SDA1, yellow) |
| SCL | Pin 5 (GPIO3 / SCL1, blue) |
| CSB | leave unconnected (board pulls it high - selects I2C mode, not SPI) |
| SDO | leave unconnected for address `0x77` (board pulls it high by default), or tie to GND for `0x76` |

One-time setup on the Pi:

```bash
sudo raspi-config   # Interface Options -> I2C -> enable, then reboot
sudo apt install -y i2c-tools
i2cdetect -y 1       # should show the sensor at 77 (or 76 if SDO is grounded)
```

Enable it with `CARPEDIEM_USE_BME280=true` (off by default, and *forced*
off under `CARPEDIEM_DO_FAKE` - unlike the UPS monitor/matrix, a real
reading only makes sense with the sensor actually wired up in front of
you; fake_data.py's illustrative `sparkfun_elec_bay_temperature`/`humidity`
values show instead). `BME280_I2C_ADDRESS`
(default `119` / `0x77`), `BME280_I2C_BUS` (default `1`, which /dev/i2c-N
to open) and `BME280_POLL_INTERVAL_SECONDS` (default `30`) are configurable
in `.env`. Readings land in the `sparkfun_elec_bay_temperature` (°C),
`sparkfun_elec_bay_humidity` (% RH) and `BME280-Barometer` (hPa, station pressure - not sea-level-
adjusted) display fields, and a `Weather280` field reflects whether the
last read succeeded, which feeds into the status matrix's combined
`Weather` dot (see "Status matrix" above).

Needs `sparkfun-qwiic-bme280` (already in `requirements.txt`) -
`sensors/bme280_sensor.py` reads the sensor via SparkFun's own
`qwiic_bme280` library rather than a hand-rolled driver. An earlier version
of this module talked to `/dev/i2c-<N>` directly with its own register-
level driver, after Adafruit's CircuitPython/Blinka stack raised `[Errno 5]
Input/output error` reading this exact sensor (even though a raw `smbus2`
transaction worked fine) and the `bme280` PyPI package turned out to have
real bugs in its calibration parsing. `qwiic_bme280` was confirmed working
against the same sensor/wiring via SparkFun's own example script
(`scripts/sf_ex_bme280.py`, used to rule out a hardware fault before
reporting the sensor to SparkFun as defective), so the hand-rolled driver
was replaced with it. If the sensor isn't found at startup (wrong
address/bus, I2C not enabled, nothing wired up), `sensors/bme280_sensor.py`
logs why and keeps retrying every poll interval rather than crashing -
plugging it in later recovers without a restart.

Lives in `sensors/`. The RTL-SDR/rtl_433 receiver (`Weather433`) lives at
the top level instead, as `bresser_rtl_client.py` - see "Bresser weather
station" above; the status matrix merges the two into one "weather" dot
(see "Status matrix" above).

## BNO055 attitude sensor (boat roll and pitch)

An Adafruit BNO055 (STEMMA QT / Qwiic, product 4646) measures how the boat
heels and trims. It feeds four display fields - `Roll` and `Pitch` (degrees:
**roll positive = starboard side down, pitch positive = bow up**),
`ImuCalibration` (0-3) and `IMU` (1 = last read worked) - which show on the Qt
HMI's **ATTITUDE** tab (hull silhouettes that tilt against an angle scale,
big readouts coloured green/amber/red by severity, and a 60 s trace of both)
and, being ordinary `display_data` fields, also in `/api/data` and the data
store push. When there is no sensor or no valid reading they are `None`, never
a stale value, and the page says NO SENSOR. (Only the Qt engine has the page;
the pygame `startrek` theme doesn't.) The iPhone app has an **Attitude** tab with
the same gauges, fed from the data store (so it updates every few seconds, without
the 60 s trace); the store keeps the angles in its history for `RETENTION_DAYS`
(default 150).

**Wiring** - the same I2C bus 1 as the BME280 (no address clash: the BNO055 is
`0x28`, or `0x29` with the ADR jumper closed -> `BNO055_I2C_ADDRESS=41`). With
the STEMMA QT cable: red -> pin 1 (3.3V), black -> pin 6 (GND), blue -> pin 3
(SDA), yellow -> pin 5 (SCL). `i2cdetect -y 1` should show `28`.

**Mounting** - fix the board rigidly (screws or good double-sided tape, not
loose) to something that moves with the hull, near the centreline and away from
the engine bed's vibration. Lying flat with its **X arrow (printed on the
board) pointing to the bow** and the component side up needs no configuration.
Any other mounting works too - on a bulkhead, upside down, turned 90 degrees -
by telling the app which sensor axis points to the bow and which points up:
`BNO055_BOW_AXIS` and `BNO055_UP_AXIS`, each one of `+X -X +Y -Y +Z -Z`
(e.g. board standing on a bulkhead with its Y arrow up and Z arrow to the bow:
`BNO055_BOW_AXIS=+Z`, `BNO055_UP_AXIS=+Y`). They must be different axes.

**Enable** with `CARPEDIEM_USE_BNO055=true` in `.env` (off by default).
Changes to `.env.example` are not copied into an existing `.env`, so on a Pi
that already has one, add the line yourself (`echo 'CARPEDIEM_USE_BNO055=true'
>> ~/CarpeDiem/.env`) and restart the service. Under `CARPEDIEM_DO_FAKE` the
real sensor is forced off like the BME280, but a simulated swell feeds
`Roll`/`Pitch` instead so the page moves on a dev machine. Settings, all
optional: `BNO055_I2C_ADDRESS` (default `40`), `BNO055_I2C_BUS` (`1`),
`BNO055_POLL_HZ` (`10`), `BNO055_MODE` (`IMU`, see "How it measures"),
`BNO055_EXTERNAL_CRYSTAL` (`true`: the Adafruit board has one),
`BNO055_BOW_AXIS` / `BNO055_UP_AXIS` (mounting, above) and
`BNO055_LEVEL_FILE` / `BNO055_CALIBRATION_FILE` (below). It needs `smbus2`
(`pip install -r requirements.txt`). If the sensor isn't found,
`sensors/bno055_sensor.py` logs why and retries every 5 s, so plugging it in
later recovers without a restart.

**Slow the I2C bus first (Raspberry Pi 4 and older).** The BNO055 stretches the
I2C clock, which the Pi's hardware I2C handles badly: you'd see `Errno 5`,
garbage readings, or a sensor that works for a while and then stalls. Slow the
bus down - the BME280 on the same bus doesn't mind:

```bash
sudo mount -o remount,rw /boot/firmware     # only with the read-only root (see above)
sudo nano /boot/firmware/config.txt          # add:  dtparam=i2c_arm_baudrate=10000
sudo reboot
```

(The Pi 5 doesn't have this bug.)

### Setting it up, step by step

Run the commands on the Pi, in the repo directory with the app's venv active.
All of this can be done while the app is running.

1. **Check the wiring.** `i2cdetect -y 1` shows `28` (and `77` for the BME280).
   Enable the sensor and restart the service; the log should say
   `BNO055 found on I2C bus 1 at address 0x28` (`grep -i bno055
   logs/carpediem.log`).
2. **Calibrate** - best done on the bench, *before* mounting. In the default
   `IMU` mode only the gyroscope and accelerometer matter (ignore `mag` and
   `sys`); both must reach `3`. Watch them as "IMU CAL n/3" in the Attitude
   page's header, or run `python -m scripts.bno055_tool live` and read the
   `cal ... gyr.. acc..` columns.
   - *Gyroscope:* lay the board flat and keep it completely still for 5-10 s.
   - *Accelerometer:* hold it still for about 3-5 s in each of six positions,
     so that every face points up in turn: flat component-side up, flat upside
     down, and standing on each of its four edges. Holding it slightly tilted
     between positions helps. It climbs 0 -> 1 -> 2 -> 3, which can take a
     minute.

   Once both are `3` the app saves the profile by itself within a few seconds
   (log: `BNO055: calibration profile saved to ./bno055_calibration.json`) and
   restores it at every start (`calibration profile restored`), so a power cut
   doesn't send the sensor back to uncalibrated. If the board is already
   mounted and can't be turned through six positions, the gyro still
   calibrates and the accelerometer improves slowly from the boat's own
   motion - but the six-position calibration is worth doing once.
3. **Mount it** rigidly (see "Mounting" above).
4. **Check the signs** with `python -m scripts.bno055_tool live`. Tip the board
   (or boat) with the **starboard side down**: roll must go **positive**. Lift
   the **bow**: pitch must go **positive**. If either is wrong,
   `BNO055_BOW_AXIS` / `BNO055_UP_AXIS` don't match how the board sits.
5. **Level it.** With the boat at rest, in calm water, nobody moving about and
   its usual load of fuel and water:
   `python -m scripts.bno055_tool level`. "Level" means the attitude you want
   the display to call zero - the boat's normal resting trim, not necessarily
   perfectly horizontal. The Attitude page should now read about 0.0 / 0.0.
   Repeat it whenever the trim changes noticeably, and after (re)mounting: a
   level taken on the bench is no good once the board is fixed to the boat.

### `scripts/bno055_tool.py` reference

Reads the same `.env` as the app (`BNO055_*` settings). It only reads from a
sensor the app has already started; if the sensor isn't running (app stopped)
it starts it itself.

| Command | What it does |
|---|---|
| `python -m scripts.bno055_tool live` | Prints, four times a second, roll and pitch (with the level offset applied), the raw gravity vector and the calibration levels (`sys`/`gyr`/`acc`/`mag`, each 0-3). For checking signs and watching calibration. Ctrl+C stops. |
| `python -m scripts.bno055_tool level` | Averages the *uncorrected* roll/pitch for 5 s and stores them in `bno055_level.json`, so that attitude reads 0 / 0. A running app picks the new file up within about 5 s - no restart. Warns if the readings wandered (the boat was moving); repeat in calmer conditions. |
| `python -m scripts.bno055_tool level --seconds 10` | Same, averaging for 10 s instead (`-s` for short) - steadier on a boat that never quite sits still. |
| `python -m scripts.bno055_tool level --clear` | Deletes the level offset again (writes 0 / 0). |
| `python -m scripts.bno055_tool save-cal` | Waits until gyro and accelerometer are both `3` (also the magnetometer in `NDOF`), then writes the calibration profile to `bno055_calibration.json`. Normally unnecessary - the running app saves the profile by itself - but it's the way to save one with the app stopped (stop the service first: it briefly interrupts the sensor). Ctrl+C gives up and saves nothing. |

Files, both relative to the working directory (so on the USB stick with the
read-only root) and git-ignored: `bno055_level.json` (`{"roll": .., "pitch":
..}`, the offsets subtracted from every reading) and `bno055_calibration.json`
(the chip's 22-byte calibration profile). Deleting either file resets that
part; delete the calibration file and restart to calibrate from scratch.

### If it doesn't work

| Symptom | Cause / fix |
|---|---|
| Attitude page says NO SENSOR; `IMU`, `Roll`, `Pitch` are `None` in `/api/data`; nothing about BNO055 in the log | `CARPEDIEM_USE_BNO055=true` is missing from `.env` (see "Enable" above), or the service wasn't restarted. |
| The page moves by itself in a smooth sine, whatever you do to the board | `CARPEDIEM_DO_FAKE=true`: that's the simulated swell. |
| `BNO055 not available (I2C open failed)` | `smbus2` isn't installed (`pip install smbus2`) or I2C is disabled (`raspi-config` -> Interface Options -> I2C). |
| `BNO055 not found on I2C bus 1 at address 0x28` | The Pi can't see the chip. `i2cdetect -y 1` should list `28`: if not, reseat the cables (the green LED only proves power); if it shows `29`, set `BNO055_I2C_ADDRESS=41`. |
| `Errno 5`, "no gravity vector yet", or it works then stalls | The clock-stretching problem: slow the I2C bus (above). |
| Roll/pitch go the wrong way, or roll and pitch are swapped | `BNO055_BOW_AXIS` / `BNO055_UP_AXIS` don't match the mounting - recheck with `live` (step 4). |
| Reads a few degrees off when the boat is level | Run `level` (step 5). |
| Drifts, or "IMU CAL" stays below 3 | Calibrate (step 2). In `IMU` mode only gyro and accelerometer count. |
| Readings jitter far more than the boat moves | The board isn't rigidly fixed, or sits on the engine bed. |

**How it measures:** not the chip's Euler angles, but its fused gravity vector
(waves, turns and vibration filtered out by the accelerometer/gyro fusion),
turned into roll and pitch in the boat's frame - so the sign conventions are
this app's own and any mounting works. `BNO055_MODE=IMU` (default) fuses
accelerometer and gyroscope only: no magnetometer, so engines and DC cables
can't disturb it and nothing needs a compass swing. `NDOF` adds the
magnetometer - only useful if you also wanted a compass heading, which this
app doesn't use (heading comes from GPS). Unit tests for the maths, the
register decoding and the monitor: `tests/test_bno055.py`.

## Web server (data API)

`web_server.py` runs a small read-only HTTP JSON API (via `aiohttp.web`,
already a project dependency - no separate framework) exposing everything
in `display_data`, for consumers on the boat's own network other than this
app's own HMI: an Arduino sketch driving a Waveshare e-ink display, and the
phone app's live camera view. (The phone's regular data does not come from
here - see "Data store" below.)
`GET /api/data` returns the full snapshot as one flat JSON object
(`{internal_label: value, ...}` - see `display_data.py` for the field
list); nothing here curates a subset, so each consumer just picks out
whichever fields it cares about.

**Watching the HMI screen remotely:** `http://<pi-address>:8080/screen` shows
what's on the Pi's own display, view only, refreshed about once a second -
open it in any browser on the boat's network (add `?w=800` to shrink the
picture on a slow link). It needs the Qt HMI (`CARPEDIEM_HMI_THEME=
StartrekGraphical`; the pygame engine can't capture itself) and the HMI window
to be up. The page itself holds no data, so it opens without a key; if
`WEBSERVER_API_KEY` is set it asks for the key once (and remembers it in that
browser), because the picture comes from `GET /api/screen.jpg`, which needs the
usual `X-API-Key` header. Several viewers share one repaint every 0.4 s, so
extra tabs don't load the Pi. To also *operate* the screen remotely you'd want
a VNC server (wayvnc + noVNC) instead - this view is deliberately read-only.

On (`CARPEDIEM_USE_WEBSERVER=true`) by default, and *not* forced off under
`CARPEDIEM_DO_FAKE` - it's a pure software service with no real-world side
effects, so it's just as useful for developing the Arduino/iPhone
consumers against fake data as for the real thing. `WEBSERVER_HOST`
(default `0.0.0.0`, i.e. every interface) and `WEBSERVER_PORT` (default
`8080`) are configurable in `.env`. A `WebServer` field reflects whether
the server is actually listening, feeding the status matrix's `WebServer`
dot (see "Status matrix" above).

Authentication is **optional**. The intended reachability is the boat's own LAN
only - don't expose this port to the internet (the phone gets its data from the
data store instead) - so by default there is no login. But the API includes your
GPS position, so set `WEBSERVER_API_KEY` in the Pi's `.env` (and restart the app)
if you're on a shared network like a marina's WiFi:

```
python -c "import secrets; print(secrets.token_urlsafe(24))"     # generate one
```

With a key set, every `/api/` request must send it as an `X-API-Key` header,
otherwise the answer is `401` (`/` stays open and only says what this is). The
comparison is constant-time. Then give the same key to each client:

- **iPhone app** (live camera only): Settings (gear) > PI API KEY. Stored in the iPhone's Keychain.
- **E-ink board:** uncomment `PI_API_KEY` in `firmware/eink_display/include/arduino_secrets.h`
  and re-flash (it sends the header only if that's defined).
- **This repo's scripts** (`web_server_sniff`, `set_fake_value`) read the key from the same `.env`.
- **curl:** `curl -H "X-API-Key: <key>" http://<pi>:8080/api/data`

It's a shared secret over plain HTTP, so it stops casual/accidental access but
not someone who can capture your network traffic - fine for the boat LAN, not a
substitute for HTTPS on the open internet.

`GET /api/vessels` returns the nearby AIS vessels (`{max_range_km,
vessels: [{mmsi, name, bearing_deg, distance_km, speed_knots, heading_deg,
category}]}`, category = moored / overtaking / fast / ok, same logic as the
Pi radar) - a list, not a scalar, so it lives outside `display_data`. The phone's
radar gets the same content via the data store.

`GET /api/system` returns the Pi's own CPU/memory/disk health and CPU temperature
(`{status: ok|warn|crit | null, cpu_percent, mem_percent, disk_used_percent,
cpu_temp_c, rows: [{label, value, level, fraction}]}`) from
`sysmetrics_monitor.py` - the same thing that feeds the HMI top bar's SYS lamp,
and a separate endpoint for the same reason that monitor stays out of
`display_data` (host stats, not boat telemetry). `rows` are the pre-formatted
lines of the SYS popup, so every display shows identical numbers and colors.

**Tapping the SYS lamp** (top bar, either HMI engine, and the iPhone app) opens
that popup: CPU, memory and disk usage plus the Pi's own temperature (from
`psutil`, or `/sys/class/thermal` as a fallback; `n/a` where there's no sensor,
e.g. a Windows dev machine). Tap anywhere to close. The temperature is colored
by `CARPEDIEM_SYSMETRICS_TEMP_WARN_C`/`_CRIT_C` (default 70/80, from Raspberry
Pi's documented limits: the CPU throttles itself from 80C, the GPU from 85C)
and, like CPU/memory/disk, feeds the SYS lamp - a hot Pi turns it orange, then
red. A missing sensor never counts as a fault.

**Purple SYS lamp = the Pi can't push to the data store** (see below), on either
HMI engine. It needs 2 pushes in a row to fail (about 20 s at the default interval),
so one dropped packet doesn't flash it, and it clears at the first successful push.
A missing `PUBLISH_URL`/`PUBLISH_API_KEY` turns it purple straight away. Red (a
critical CPU/memory/disk/temperature reading) takes priority over purple, so a
problem with the Pi itself is never hidden behind a network problem. Tap the lamp:
the popup then shows PUSH FAILING and a DATA STORE line with how long ago the last
push worked. That line exists only on the Pi's own popup, not on the phone's.

## Data store (how the phone gets its data)

The Pi **pushes** its data to a small store, and the phone app **reads** it from
there - no VPN, and nothing on the boat has to be reachable from outside. The
store lives in [server/](server/README.md): one Docker container (Python + SQLite)
for the Synology NAS, with automatic cleanup of old history
(`RETENTION_DAYS=-1` never, `30` = older than 30 days, ...).

`publisher.py` does the pushing, every `PUBLISH_INTERVAL_SECONDS` (default 10) -
one gzipped JSON document (~1.5 KB) with the same content as `/api/data`,
`/api/vessels` and `/api/system`, plus any new Ring camera snapshot. Off unless
you set, in the Pi's `.env`:

```
PUBLISH_BACKEND=synology
PUBLISH_URL=https://carpediem.example.synology.me
PUBLISH_API_KEY=<the store's WRITE_API_KEY>
```

It also runs under `CARPEDIEM_DO_FAKE=true`, so the phone can be tried against
fake data - use a separate test store for that, not the one holding real boat data.
A failed push is simply retried next cycle (the store only ever needs the latest
state), and is logged on the first failure and then every 30th.

Which datastore is behind it is deliberately swappable (`PUBLISH_BACKEND` on the Pi,
`STORAGE_BACKEND` on the server, a `DataSource` in the app) - see
[server/README.md](server/README.md#choosing-a-different-datastore) for how a
Cloudflare Worker or Supabase fits in later.

## iPhone app

`mobile/` is a portrait-mode iPhone app (Expo / React Native / TypeScript) that
mirrors the Pi display's main screen and tabs, reading from the data store above -
see [mobile/README.md](mobile/README.md). It starts in demo mode with built-in
sample data; enter the store's address and read key in its settings. Its LINK
lamp is green while the store answers with fresh data, orange when the store
answers but its newest data is old (the boat stopped reporting), red when the
store can't be reached. It needs Node to build (`npm install` in `mobile/`); note
`node_modules/` is big, so keep this repo out of OneDrive sync if you can.

## E-ink dashboard

`firmware/eink_display/` is a separate ESP32-S3 Arduino sketch (kept in
this repo alongside the Python app and `reference/arduino/`'s original
sketch, rather than a separate repo) - an e-ink instrument display driven
by a Waveshare IT8951 e-Paper Driver HAT (B), polling the web server
above over the boat's own WiFi. See
[firmware/eink_display/README.md](firmware/eink_display/README.md) for
the full wiring table (signal, GPIO, wire color), library requirements,
and setup steps.

## Architecture note

The original was a single-threaded Arduino `loop()` polling every
subsystem in turn, with a hand-rolled "only reconnect every 5 minutes"
gate to avoid one slow subsystem stalling the others. The Python port
instead runs each subsystem as its own `asyncio` task, all writing into
the same lock-protected `display_data` store - there's no shared loop to
stall, and each task retries itself on its own schedule.

## Original Arduino sketches

`reference/arduino/` keeps the two source sketches this was ported from
(`CarpeDiem_v4_5_20260830c.ino`, `ais_nearby_vessels_7.ino`), for
provenance and side-by-side comparison. They're not used by anything at
runtime.

## Running at boot (systemd)

`systemd/carpediem.service` starts the app automatically on boot and
restarts it if it crashes. Adjust `User=`/`WorkingDirectory=`/`ExecStart=`
if your username or checkout path differs from `shvanwijlen` /
`/home/shvanwijlen/CarpeDiem`, then:

```bash
sudo cp systemd/carpediem.service /etc/systemd/system/carpediem.service
sudo systemctl daemon-reload
sudo systemctl enable --now carpediem.service
```

Logs still go to `logs/carpediem.log` as usual; `journalctl -u carpediem
-f` also works since the console handler's output is captured by systemd.
After any `git pull`, restart the service to pick up the change:
`sudo systemctl restart carpediem.service`.

The UPS shutdown script's `sudo vcgencmd`/`sudo shutdown` calls need the
passwordless sudoers entry described in `scripts/pld_shutdown.sh` for
whichever user runs the service.

## Read-only root (surviving power cuts without a shutdown)

Without a UPS, yanking power while the SD card is being written can
corrupt it. The fix: the SD card (OS only) is made read-only via
Raspberry Pi OS's overlay filesystem, and everything that changes - the
repo, `.env`, `logs/`, `gpx_tracks/`, `ring_snapshots/`, the Ring token -
lives on a USB stick formatted ext4 (journaled, self-repairing) mounted at
`/mnt/data`. All of those paths are relative to the working directory, so
no config changes are needed beyond moving the checkout.

**One-time setup** (do it *before* enabling the overlay; afterwards,
changes to the SD card are lost on reboot):

```bash
sudo systemctl stop carpediem
lsblk                                  # identify the stick (e.g. sda1) - the next step ERASES it
sudo umount /media/shvanwijlen/KINGSTON   # desktop auto-mount; unmount before formatting
sudo mkfs.ext4 -L carpedata /dev/sda1
sudo mkdir /mnt/data
sudo blkid /dev/sda1                   # copy the UUID
echo 'UUID=<uuid>  /mnt/data  ext4  defaults,noatime,nofail,x-systemd.device-timeout=10  0  2' | sudo tee -a /etc/fstab
sudo systemctl daemon-reload && sudo mount -a
sudo chown shvanwijlen: /mnt/data

mv ~/CarpeDiem /mnt/data/CarpeDiem
ln -s /mnt/data/CarpeDiem ~/CarpeDiem  # service file keeps working unchanged
```

Then install the updated service (it has `RequiresMountsFor=/mnt/data`),
cap the in-RAM journal (`Storage=volatile` and `RuntimeMaxUse=50M` in
`/etc/systemd/journald.conf`), finish any other OS setup (Wi-Fi, SSH keys,
apt packages), and finally `sudo raspi-config` -> Performance Options ->
Overlay File System: enable it, and answer yes to write-protecting the
boot partition. **Before rebooting**, stop the overlay from wrapping the
stick in RAM too (by default overlayroot overlays every submount, so
writes to `/mnt/data` would silently vanish at reboot):

```bash
sudo mount -o remount,rw /boot/firmware    # only needed if already write-protected
sudo sed -i 's/overlayroot=tmpfs/overlayroot=tmpfs:recurse=0/' /boot/firmware/cmdline.txt
cat /boot/firmware/cmdline.txt             # must stay ONE line, now with recurse=0
sudo reboot
```

Afterwards `findmnt /` should show `overlayroot` and `findmnt /mnt/data`
must show `/dev/sda1 ext4` (not `overlay`) - if it shows overlay, writes
to the stick are going to RAM.

**Day to day:** `git pull`, editing `.env`, `pip install` and reading logs
all work as before, because they touch the stick. Restart the service
afterwards. Avoid pulling when power is flaky - a cut mid-pull can damage
the repo (`git fsck`, or re-clone).

**OS-level changes** (apt, Wi-Fi, systemd units, SSH keys): `sudo
raspi-config` -> disable the overlay and boot write-protection, reboot,
make the change, re-enable both, reboot.

**Clock:** the Pi has no battery-backed clock, and `fake-hwclock` can't
save its time on a read-only card, so after a boot the time is stale until
systemd-timesyncd reaches an NTP server over WiFi/internet (usually
seconds after the network is up). The service therefore waits up to 30 s
(`ExecStartPre` in `carpediem.service`, returning as soon as
`NTPSynchronized` is `yes`) before starting the app. With no internet it
starts anyway after 30 s, and timestamps will be wrong.

## What's not here yet

- The actual display renderer (waiting on the "magedok" screen / possibly
  reusing the Waveshare e-Paper ESP32 Driver Board as a second display
  fed by a small webservice from this app - see PORTING_NOTES.md).
