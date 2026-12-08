# TODO: making the weather station easy to own

Ideas for turning the station into something a non-technical person enjoys owning and never
needs help with. The phases are in order of operations: each one builds on the ones before it.
Some phases come early because they stop problems or support calls that would otherwise get
worse as features are added. Other phases are early because later features depend on them.

| Phase | Theme | Area |
|------:|-------|------|
| 0 | Validate the current build on the Pi 3B | Foundation |
| 1 | Weather without an API key, plus town-name search | Setup |
| 2 | New hardware: 7.5" display, CO₂ and pressure sensors | Hardware |
| 3 | Plain-language status messages | Setup |
| 4 | Button gestures, safe shutdown, CO₂ calibration, factory reset | Reliability |
| 5 | Power-cut and SD-card protection, watchdog | Reliability |
| 6 | One-click updates, backup and restore | Reliability |
| 7 | "Something's wrong" alerts to the owner's phone | Reliability |
| 8 | Printed setup card with a WiFi QR code | Setup |
| 9 | Display icons and a new layout: forecast, sun, moon | Enjoyment |
| 10 | Weather warnings banner | Enjoyment |
| 11 | Night mode | Enjoyment |
| 12 | History, trends, pressure trend and comfort hints | Enjoyment |
| 13 | Personal touches | Enjoyment |
| 14 | Messages from family | Enjoyment |
| 15 | Aurora forecast | Enjoyment |

## Before Christmas 2026

The station is a Christmas present, so only this much has to be done and proven before it is
given away (about Dec 22). Everything else waits until after.

1. Phase 0 on the Pi 3B (one evening).
2. Phase 2, trimmed: see "Christmas scope" in Phase 2. If the 7.5" panel isn't drawing the
   full screen by Dec 15, ship with the clock refreshing every 5 minutes instead of using
   partial refresh.
3. Two render fixes: catch every error around the weather fetch so a bad response can't stop
   the screen from drawing (`render.get_weather` only catches `OSError`, `ValueError` and
   `NetError` today, so `http.client.IncompleteRead` ends the run), and fetch weather every
   10 to 15 minutes instead of every minute, using the cache in between.
4. Remote help: install Tailscale (with the recipient's OK) and save an image of the finished
   SD card. Cap the journal size or keep it in RAM.
5. A 48-hour soak test in the closed box on another WiFi network (a phone hotspot works):
   reboot it, turn the router off, pull the power.
6. A hand-made version of the Phase 8 card: hotspot name and password, the web address, "hold
   the button 5 seconds to change WiFi", "use Shut down on the Status page before unplugging",
   and how to reach Mike. Ask the recipient whether their router has a 2.4 GHz network, because
   the Pi 3B can't join 5 GHz-only WiFi.

---

## Ground rules for every phase

- [ ] All existing tests still pass: `python3 -m unittest discover -s tests -t .`
- [ ] New logic has unit tests that use fakes (for example `tests/fake_i2c.py`) and need no Pi hardware.
- [ ] The web app loads nothing from the internet (no CDNs), because the hotspot has no internet.
- [ ] `install.sh` stays safe to run again, and it migrates existing installs: settings are
      kept and new keys get defaults in `epaper_station/settings.py` `DEFAULTS`.
- [ ] Anything the owner sees, on screen or on the web page, uses plain language. After
      Phase 3 that means going through the message catalog.
- [ ] Network calls have timeouts, and a failed call never blanks the screen.
- [ ] `README.md` is updated in the same change.
- [ ] Each phase ends with its on-Pi checks, run on real hardware.

---

## Phase 0: Validate the current build on the Pi 3B

**Why first:** the WiFi hotspot, web app and automated installer have only been tested with
fakes. Every later phase builds on them, so they have to be proven on real hardware first.
This runs on the Raspberry Pi 3 Model B that goes in the gift, with the old 4.3" UART display
if it is still on hand, on the bench, before the Phase 2 hardware goes in. Bugs in the
existing software are then never mixed up with bugs in the new display driver.
The Phase 2 code has replaced the 4.3" UART driver, so either run Phase 0 from commit `79a3351`
(the last one with the old driver) or fold these checks into the Phase 2 bench test on the 7.5" panel.

**Requirements**
- The Raspberry Pi 3 Model B V1.2 with a fresh Raspberry Pi OS image (Bookworm or newer), and
  a momentary push button on GPIO 17. The button stays on GPIO 17 for this phase only;
  Phase 2 moves it to GPIO 27.
- The Waveshare 4.3" UART display if it is still on hand. Without it, skip the "screen shows"
  checks and read the same messages on the web Status page instead.
- The DHT22 is optional; it is replaced in Phase 2.
- A phone, the home WiFi network, and a second WiFi network (or a phone hotspot) for testing.
  The Pi 3B's WiFi is 2.4 GHz only, so both networks need a 2.4 GHz band.

**Steps**
- [ ] Run `sudo ./install.sh --reboot` on a fresh image, and confirm the screen draws after the reboot.
- [ ] Run `sudo ./install.sh` again and confirm it reports no boot changes and makes no new backups.
- [ ] Unplug the Ethernet cable with no saved WiFi and reboot. Within about 90 s the screen shows the hotspot name, password and address.
- [ ] Join the hotspot from the phone. The setup page opens on its own (captive portal). Log in with the hotspot password, and you are made to set an admin password.
- [ ] Join the home network from the wizard. The phone drops off the hotspot, and the screen shows "Connected to … <address>".
- [ ] Enter a wrong password: the screen shows "Could not join …" and the hotspot comes back.
- [ ] Turn the router off for more than 5 minutes: the hotspot starts. Turn it back on: the station rejoins within one retry period.
- [ ] Hold the button for 5 s: the hotspot starts while the network is up, and it stops after 15 minutes with no page visits.
- [ ] Add a hidden network manually. Change the units and time zone, then press "Refresh display".
- [ ] Note every failure as a bug and fix it before starting Phase 1.

**Testing**
- [ ] Everything above passes. `journalctl -u epaper-station` shows no tracebacks.

**Expected outcome:** a baseline proven on hardware. The known risk is the Pi 3B's WiFi chip in
hotspot mode (single radio, switching between hotspot and client); it is either confirmed
working or logged as a bug.

---

## Phase 1: Weather without an API key, plus town-name search

**Why now:** the OpenWeatherMap API key is the hardest setup step for a non-technical owner.
The forecast, sunrise/sunset and alerts phases (8, 9) need data that Open-Meteo provides for
free, so changing the weather source comes first.

**Depends on:** Phase 0 (hardware validation still pending).

**Status:** Software implemented and tested without Pi hardware. Phase 1 remains open until
Phase 0 and the on-Pi acceptance checks pass. Ambiguous migrations require owner selection
after automatic ZIP disambiguation fails; they retain cached weather.

**Requirements**
- Use Open-Meteo (`https://api.open-meteo.com/v1/forecast`, no key). It is free for
  non-commercial use; **if the station will ever be sold, check Open-Meteo's terms first.**
- Look up places with Open-Meteo geocoding (`https://geocoding-api.open-meteo.com/v1/search?name=…`).
  It returns latitude, longitude, region, country and **time zone**.
- Settings change from `zip` to `place_name`, `latitude`, `longitude` and `timezone`. The time zone
  is set automatically from the chosen place.
- Open-Meteo reports conditions as WMO weather codes, not OpenWeatherMap icon codes. Map them
  to the existing BMP icons.
- Existing installs keep working: migrate the current zip code and city without asking the owner.

**Steps**
- [x] Add `epaper_station/weather.py` with `fetch_current_and_daily(lat, lon, units)`. It returns the same weather dict that `render.py` uses today, plus a `daily` list for later phases.
- [x] Add a WMO-code to bitmap table (codes 0 / 1–3 / 45–48 / 51–67 / 71–77 / 80–82 / 95–99 → CLRSKY / FWCLDS·SCTCLDS·BRKCLD / MIST / RAIN·SHWR / SNOW / SHWR / THNDR), and a day/night choice from `is_day`.
- [x] Add `epaper_station/geocode.py` with `search(name)`, returning up to 5 matches as `{label: "Wasilla, Alaska, US", lat, lon, timezone}`.
- [x] Settings page: replace the zip and API-key fields with a "Town or city" search box and a list of matches to pick from. On save, store the place and call `netctl.set_timezone()` with the place's time zone.
- [x] Migration in `settings._load_unlocked()`: if `latitude` is empty and `city` is set, mark the place as needing a lookup. The first online render resolves it with `geocode.search(city)`, filtered to US results when a zip code exists.
- [x] Remove `owm_api_key` from `DEFAULTS` and the settings page. Keep the `OWM_API_KEY` environment variable only if OpenWeatherMap is kept as a fallback source; otherwise delete it.
- [x] `render.py`: replace `fetch_weather()` with the new module, and keep the existing cache and "Weather as of" behaviour.
- [x] Remove the IP lookup (`geo_ip.py`) or keep it only to suggest a town in the search box.

**Testing**
- [x] Unit: build the Open-Meteo request (units, coordinates, `timezone=auto`), map every WMO code, parse a saved sample response, and parse geocoding results into labels.
- [x] Unit: migrate an old `config.json` that has `zip`, `city` and `owm_api_key`.
- [x] Web: searching "Wasilla" lists matches, and choosing one saves the coordinates and calls `set_timezone`.
- [ ] On Pi: fresh setup with no API key shows live weather. An existing install updates and keeps showing weather without the owner doing anything.

**Expected outcome:** setup is "type your town, pick it from the list". There's no account,
no API key and no time-zone menu, and it works outside the US.

---

## Phase 2: New hardware: 7.5" display, CO₂ and pressure sensors

**Why now:** every later phase that touches the screen (messages, gestures, layout, banner,
night mode) depends on the display's size, fonts and refresh behaviour. Building them on the
4.3" UART display would mean doing them twice. The DHT22 and its unmaintained `Adafruit_DHT`
library are also the station's least reliable part.

**Depends on:** Phase 0 (the Pi 3B is proven with the existing software).

**Status:** Software implemented and tested without Pi hardware (2026-10-25). The bench spike
and the on-Pi checks are open until the parts are wired up.

**Requirements**
- Parts (on hand, confirmed Dec 7):
  - Raspberry Pi 3 Model B V1.2: 1 GB, WiFi 2.4 GHz only, micro-USB power.
  - Waveshare 7.5" e-Paper HAT V2 (SKU 13504; 800×480, black and white, SPI). V2 is
    confirmed on the panel.
  - A generic blue SCD41 breakout (CO₂, temperature, humidity; I²C address 0x62).
  - Adafruit BMP280 (product 2651): temperature and pressure only, **no humidity**. I²C
    address 0x77 by default, 0x76 if SDO is tied to GND. Chip ID 0x58 (a BME280 would be 0x60).
  - Adafruit tactile buttons (product 1490).
  - Not used: the Adafruit SEN6x QT adapter (product 6331) and the JST GH 6-pin cable
    (product 5754). They only fit Sensirion SEN6x modules.
- Everything is wired, not stacked on the Pi, because the parts mount in different places in
  the wooden tissue box:
  - Panel behind the front-wall window. The window grows to the 163 × 98 mm display area; the
    panel outline is 170 × 111 mm, so measure the inside height of the front wall first. The
    driver board mounts on the back of the front wall next to the panel's ribbon, with the
    supplied 20 cm cable running to the Pi. Don't bend the ribbon sharply at the panel edge.
  - Pi 3B in the floor notch (same 85 × 56 mm board as before). Use a good 5V 2.5A micro-USB
    supply (the official one); a weak supply causes undervoltage resets and SD card
    corruption. The existing power notch fits. Drill a few vent holes near the Pi.
  - SCD41 and BMP280 together on a side wall, behind a few small vent holes to the room, as far
    from the Pi as the box allows (its heat raises the temperature reading). Keep tissue lint
    off the sensor openings. The SCD41 has no Qwiic/STEMMA QT socket, so wire the two
    boards together.
- Wiring (physical pin numbers):

  | Part      | Signal | Pi pin                      |
  |-----------|--------|-----------------------------|
  | Display   | VCC    | 1 (3.3V)                    |
  | Display   | GND    | 20                          |
  | Display   | DIN    | 19 (GPIO 10, SPI MOSI)      |
  | Display   | CLK    | 23 (GPIO 11, SPI SCLK)      |
  | Display   | CS     | 24 (GPIO 8, SPI CE0)        |
  | Display   | DC     | 22 (GPIO 25)                |
  | Display   | RST    | 11 (GPIO 17)                |
  | Display   | BUSY   | 18 (GPIO 24)                |
  | Display   | PWR    | 12 (GPIO 18), if the board has it |
  | Sensors   | VIN    | 17 (3.3V)                   |
  | Sensors   | GND    | 9                           |
  | Sensors   | SDA    | 3 (GPIO 2)                  |
  | Sensors   | SCL    | 5 (GPIO 3)                  |
  | Button    |        | 13 (GPIO 27) and 14 (GND)   |

  Check these against the labels on the HAT's driver board. The display's RST uses
  GPIO 17, so **the button moves to GPIO 27**.
- The SCD41 board (ACEIRMC, 4-pin header: GND, VDD, SCL, SDA) has no regulator and its
  10k pull-ups go to VDD, so power it from **3.3V only**. At 5V it would pull the Pi's SDA/SCL
  pins to 5V. It has no Qwiic socket: solder the header or wires, and join it to the BMP280's
  four wires. The Adafruit BMP280 has its own regulator, but power it from 3.3V too so the
  whole I²C bus stays at 3.3V.
- Screen updates: the panel does a full refresh in about 4 s (it flashes), a fast refresh
  in 1.5 s and a partial refresh in 0.4 s (no flash). The clock still changes every minute,
  but only the areas that changed are redrawn with a partial refresh. A full refresh runs
  when the station starts, when the screen switches between modes (normal, hotspot, notice),
  and once an hour to clear ghosting. Set the hourly default from Waveshare's notes on how
  many partial refreshes are allowed between full ones.
- The whole screen is drawn on the Pi as an 800×480 black-and-white Pillow image. Nothing is
  stored on the display. The icons only ever lived on the old display's SD card, so they are
  made new. As built: DejaVu Sans and the Weather Icons font ship in `epaper_station/assets/`
  (with their licences), so the screen is the same on every install and in the tests, and
  icons scale to any size.
- The panel is put to sleep after every update; Waveshare warns against leaving it powered.
- Sensors: the BMP280 gives the temperature shown on screen (it heats itself less than the
  SCD41) and the pressure. The SCD41 gives CO₂ and humidity, and is passed the BMP280's
  pressure so its CO₂ reading is corrected for altitude. The SCD41 measures humidity at its
  own temperature, which runs warmer than the room, so its relative humidity reads low.
  Correct it: work out the dew point from the SCD41's temperature and humidity (Magnus
  formula), then the relative humidity at the BMP280's temperature. If the BMP280 is missing,
  show the SCD41's own temperature and humidity and no pressure. If the SCD41 is missing, show
  no CO₂ or humidity line. The SCD41 runs continuously
  (a reading every 5 s), so the long-running service owns the sensors, not the per-minute
  render run.
- **Christmas scope:** the Pi 3B, the panel, both sensors, the 800×480 port of the current
  layout and the installer changes are needed for the gift. The partial-refresh clock is
  wanted but has a fallback: if the spike below fails or runs late, do a full refresh every
  5 minutes and show the time without the flash every minute. The new icons can be simple
  ones; Phase 9 redoes them.
- Debian packages only, no pip: `python3-pil`, `python3-spidev`, `python3-smbus2`,
  `python3-gpiozero`, `python3-lgpio`, `i2c-tools`.

**Steps**
- [ ] Spike first, on the bench: the per-minute render runs from cron and puts the panel to
      sleep in between. Check that a partial refresh still works after waking the panel from
      sleep with the previous frame resent as its base image. If it doesn't, keep the panel in
      standby between updates instead, or move rendering into the `epaper-station` service.
      Write the result here before continuing.
- [x] Vendor Waveshare's `epd7in5_V2.py` driver (keep its licence header) as
      `epaper_station/epd7in5_v2.py`, using gpiozero/lgpio and spidev. Wrap it in
      `epaper_station/display.py` with `full(image)`, `partial(image, box)` and `sleep()`, so
      tests can swap in a fake. As built: Waveshare's command sequences are kept, but the
      data handling is rewritten (theirs inverts with Python's `~`, has operator-precedence
      bugs in the partial window and always sends a full-screen buffer), and a stuck BUSY line
      raises after 30 s instead of hanging the render.
- [x] `render.py`: draw each screen into a Pillow image instead of sending UART commands.
      Keep the last frame in `/run/epaper_clock/last_frame.png` with a record of when the last
      full refresh ran. Compare the new frame with it: no change means no update, a changed
      area means a partial refresh of its bounding box, and a mode change or the hourly slot
      means a full refresh. The existing render lock stays.
- [x] Port the current layout to 800×480 (time strip, outdoor weather, indoor readings,
      message box), adding a CO₂ line ("CO₂ 640 ppm") and pressure. The hotspot screen and
      messages keep working. Phase 9 does the real redesign.
- [x] Make new versions of the 9 weather icons, for example from the Weather Icons set (SIL
      OFL), and record their source and licence. As built: drawn as glyphs of the Weather
      Icons font (`render.ICONS`, day and night variants); see `epaper_station/assets/README.md`.
- [ ] Add `epaper_station/sensors.py`: small SCD41 and BMP280 drivers on smbus2 (SCD41:
      start/stop periodic measurement, read with CRC check, set ambient pressure, set
      temperature offset, forced recalibration, automatic self-calibration on/off; BMP280:
      check chip ID 0x58 at 0x77 then 0x76, forced-mode read with the datasheet
      compensation), the dew-point humidity correction, `detect()` and `read_indoor()`
      returning temperature, humidity, pressure and CO₂, each possibly `None`. Move `render.read_indoor()` into it.
      As built: the SCD41 driver and a BME280/BMP280 driver (it reads the chip ID and skips
      humidity on a BMP280) are done. Still to do: the dew-point humidity correction and the
      SCD41 temperature offset; until then the screen shows the SCD41's own humidity, which
      reads low.
- [x] `manager.py`: a sensor thread that reads every 30 s and publishes the reading with a
      timestamp through `runtime_state`. `render.py` shows "Sensor error" when the reading is
      older than 5 minutes.
- [x] Settings migration: `button_gpio` 17 becomes 27, because GPIO 17 is now the display's
      RST. Any other custom pin is kept, but refuse pins the display or I²C use (2, 3, 8, 10,
      11, 17, 18, 24, 25).
- [x] Installer: turn on SPI (`dtparam=spi=on`) and I²C (`dtparam=i2c_arm=on`), install the
      packages above, and stop installing `pyserial` and `Adafruit_DHT`. Drop the SPI warning
      and stop adding the UART lines (`enable_uart`, `disable-bt`, console removal) on new
      installs. On upgraded installs leave existing UART lines in place; they are harmless.
      Report the sensors it finds (`i2cdetect`-style probe) in the summary. As built: it
      checks the service is publishing a sensor reading rather than probing the bus itself,
      which would interrupt the SCD41's measurements; `python3 -m epaper_station.sensors`
      is the full check.
- [x] Remove `waveshare_epaper.py`, `DHT_PIN`, the UART and DHT test stubs, and the
      `load_pic` notes in `render.py`.
- [x] README: new parts list, wiring, mounting notes, and the button's new pin.
- [ ] README: photos of the rebuilt box.

**Testing**
- [x] Unit: frame comparison (no change → no update; only the clock changed → partial refresh
      of the clock box; hotspot ↔ normal → full refresh; hourly full refresh; no last frame
      after boot → full refresh), using a fake display that records calls.
- [x] Unit: every screen state renders an 800×480 1-bit image, and every string fits its box
      (Pillow font metrics).
- [ ] Unit: SCD41 CRC (the datasheet example 0xBEEF → 0x92) and rejecting a bad CRC; BMP280
      compensation against the datasheet example (temperature 25.08 °C, pressure 100653 Pa);
      the humidity correction (same temperature → unchanged; SCD41 5 °C warmer → higher
      humidity at the BMP280's temperature); detection and fallbacks with fake I²C;
      a stale reading shows "Sensor error".
- [x] Unit: settings migration from `button_gpio` 17 to 27, and refusing a display pin.
- [x] Unit: the installer turns on SPI and I²C and no longer adds UART lines on a new install.
- [ ] On Pi: the CO₂ sensor is a genuine SCD41. It returns a serial number, passes its
      built-in self-test, and answers a single-shot measurement, which only the SCD41 supports
      (an SCD40 doesn't). `sudo python3 -m epaper_station.sensors` runs all three.
- [ ] On Pi: `i2cdetect -y 1` shows 0x62 and 0x77 (or 0x76). For 24 h the clock changes every
      minute without flashing, a full refresh runs once an hour, and ghosting stays acceptable.
- [ ] On Pi, in the closed box: after 2 h the temperature is within ±1° of a reference
      thermometer and the corrected humidity within ±5 % of a reference hygrometer. CO₂ reads about 420–450 ppm next to an open window and rises when you
      breathe near the vents.

**Expected outcome:** a larger, sharper screen whose clock ticks without flashing, plus
indoor CO₂ and pressure, all from parts that are wired into the box rather than stacked on
the Pi.

---

## Phase 3: Plain-language status messages

**Why now:** the owner should never see raw errors like "HTTP Error 401". Every later phase
adds new things that can fail, so the message system has to exist before they do.

**Depends on:** Phase 1 (its new errors are the first to go into the catalog), Phase 2 (the
screen and fonts the text has to fit).

**Requirements**
- One catalog of messages. Each entry has a code, short screen text (fits the message box on the
  800×480 screen in the Phase 2 font),
  a longer explanation for the web page, and a suggested action.
- Technical detail still goes to the journal and to the Status page under "Details", never to the screen.
- The screen shows the settings address now and then, and includes the IP address, because Android often can't open `.local` names.

**Steps**
- [ ] Add `epaper_station/messages.py` with entries such as `NO_INTERNET`, `WEATHER_SERVICE_DOWN`, `SENSOR_FAILED`, `CO2_SENSOR_FAILED`, `CLOCK_NOT_SYNCED`, `HOTSPOT_FAILED`, `WIFI_PASSWORD_WRONG` and `PLACE_NOT_SET`.
- [ ] Change `render.get_weather()`, `network_monitor` and `webapp` to raise or publish message codes instead of exception text.
- [ ] `runtime_state`: store `message_code` plus `detail`. The screen and the web page look up the text by code.
- [ ] Status page: a "What's wrong and what to do" card, with the technical detail tucked under a "Details" toggle.
- [ ] Screen: when there's nothing to report, show "Settings: http://<ip>" in the message box for one refresh out of every 10.
- [x] WiFi page: show the result of the last connection attempt and pre-select a network that failed (done; `last_connect` in `runtime_state`). Move its wording into the catalog with the rest.

**Testing**
- [ ] Unit: every code has text that fits the screen box. Measure with Pillow's font metrics; assert at most 2 lines.
- [ ] Unit: no exception text reaches `draw_messages()`. Feed in errors and check the screen shows only catalog text.
- [ ] On Pi: unplug the router and confirm the screen says "Can't reach the internet. Check that your router is on."

**Expected outcome:** every problem on the screen comes with a plain explanation and what to do about it.

---

## Phase 4: Button gestures, safe shutdown, CO₂ calibration, factory reset

**Why now:** pulling the plug is the most likely way an owner damages the SD card. A
shutdown gesture is cheap and has to exist before Phase 5 and before the printed card in Phase 8.

**Depends on:** Phase 2 (the button's new pin and the SCD41), Phase 3 (the gestures show
catalog messages).

**Requirements**
- One button on GPIO 27 (moved there in Phase 2). Gestures:
  - short press: refresh the screen
  - hold 5 s: WiFi setup (hotspot), as today
  - hold 10 s: shut down
  - hold 15 s: calibrate CO₂ against fresh air
  - hold 20 s: factory reset
- The screen confirms each action as it happens. Shutting down ends on a screen that says
  "Safe to unplug"; e-paper keeps the image with no power.
- A factory reset asks for confirmation (press again within 10 s). It clears saved WiFi
  networks, the admin password and settings, but keeps the hotspot name and password, so the
  printed card from Phase 8 stays valid.
- CO₂ calibration, because the SCD41's automatic self-calibration assumes it sees fresh
  outdoor air (about 420 ppm) at least once a week. A house kept shut through an Alaskan winter
  may never get there, so its readings drift. The calibration works like this:
  1. Release the button at 15 s. The screen says "Open a window next to the station, then press
     the button to start." Nothing happens without that second press (within 60 s).
  2. A 5-minute countdown shows the live CO₂ reading, which the 0.4 s partial refresh makes
     possible. Any press cancels it.
  3. At the end, the station calibrates only if the reading has been steady (changed less than
     about 30 ppm over the last minute). The sensor is set to `co2_outdoor_ppm` (default 420)
     and the screen shows "CO₂ calibrated (was reading 612, now 420)". If the air wasn't
     steady, it says so and changes nothing.
- The Status page has a "Calibrate CO₂" button that runs the same steps, showing the countdown
  on the page as well as on the screen.

**Steps**
- [ ] Replace `start_button()` in `manager.py` with a gesture handler. Use gpiozero `when_held` with `hold_repeat=True` and track how long the button has been held, so the screen can count up through "Release now for: WiFi setup / Shut down / Calibrate CO₂ / Reset". The count-up uses partial refreshes, so it doesn't flash.
- [ ] Add `render.py --message CODE`, which draws a full-screen notice for shutting down, "Safe to unplug" and reset confirmation.
- [ ] Add `netctl.forget_all_networks()` and `settings.factory_reset()` (which keeps `hotspot_ssid`, `hotspot_psk` and `secret_key`).
- [ ] Shutdown: draw the "Safe to unplug" screen, then call `netctl.shutdown()`.
- [ ] Status page: add "Shut down" (already there) and "Factory reset" (behind a confirmation).
- [ ] Add `epaper_station/co2_calibration.py`: the wait-for-press, countdown, steadiness check and
      call to `sensors.calibrate_co2(ppm)`, driven by the sensor thread's readings. It reports
      progress through `runtime_state` so the screen and the Status page show the same thing.
- [ ] Settings: `co2_outdoor_ppm` (default 420) and `co2_auto_calibration` (default on, with a
      plain explanation of when to turn it off). Add the catalog messages `CO2_CALIBRATE_READY`,
      `CO2_CALIBRATING`, `CO2_CALIBRATED`, `CO2_AIR_NOT_STEADY` and `CO2_CALIBRATION_FAILED`.

**Testing**
- [ ] Unit: the gesture handler, with a fake clock and fake button, maps each hold length (5, 10, 15, 20 s) to the right action. Releasing early does nothing.
- [ ] Unit: CO₂ calibration with a fake sensor and clock. No second press means nothing happens; a press during the countdown cancels; unsteady readings don't calibrate; steady readings calibrate to `co2_outdoor_ppm`; a sensor failure shows `CO2_CALIBRATION_FAILED`.
- [ ] Unit: factory reset clears the right keys and keeps the hotspot ones.
- [ ] On Pi: each gesture works. After a shutdown the screen reads "Safe to unplug" with the power removed.
- [ ] On Pi: calibrate with a window open; the reading ends near 420 ppm and is still plausible the next day.

**Expected outcome:** the owner can turn the station off safely, start WiFi setup, calibrate
the CO₂ sensor or reset it using only the button, and the screen guides them through each.

---

## Phase 5: Power-cut and SD-card protection, watchdog

**Why now:** a corrupted SD card ends ownership for a non-technical person. This has to be in
place before the station goes into someone's home.

**Depends on:** Phase 4 (safe shutdown covers the planned power-offs).

**Requirements**
- **Do not use the full read-only overlay** (`raspi-config` "overlay file system"). It throws
  away every write at reboot, which would lose saved WiFi networks
  (`/etc/NetworkManager/system-connections`), `config.json` and time-zone changes.
- Instead, cut routine writes to near zero and make the writes that matter safe if the power is cut.
- A hardware watchdog reboots the Pi if it freezes, and systemd restarts the service if it hangs.

**Steps**
- [ ] `settings._write()` and `netctl._write_keyfile()`: `fsync` the file and its folder after the rename, so a power cut can't leave an empty file.
- [ ] Move the weather cache from `/var/lib/epaper_clock` to `/run/epaper_clock`. Losing it at reboot is fine.
- [ ] Installer: set journald to `Storage=volatile` with `RuntimeMaxUse=16M` (logs live in memory), add `noatime` to the root mount, and turn off swap (`dphys-swapfile`).
- [ ] Installer: add `dtparam=watchdog=on` to `config.txt`, and set `RuntimeWatchdogSec=15` in `/etc/systemd/system.conf.d/epaper-watchdog.conf`.
- [ ] Service: `Type=notify` with `WatchdogSec=60`. The network monitor loop sends `sd_notify("WATCHDOG=1")` each time round, so a hung monitor gets restarted.
- [ ] Optional: a nightly check that warns, through Phase 7 alerts, when the SD card reports errors (`dmesg` / `journalctl -k` for mmc errors).

**Testing**
- [ ] Unit: settings and keyfile writes call `fsync`. Patch `os.fsync` and assert it was called.
- [ ] On Pi: run `sudo iotop -oa` for 30 minutes with the station idle; almost nothing is written to the SD card.
- [ ] On Pi: pull the power 10 times during normal running and during a settings save. Each boot works and `config.json` is valid.
- [ ] On Pi: `sudo sh -c 'echo c > /proc/sysrq-trigger'` (forces a kernel crash). The watchdog reboots the Pi on its own.

**Expected outcome:** the station survives being unplugged at any moment and recovers from
freezes with no help from the owner.

---

## Phase 6: One-click updates, backup and restore

**Why now:** once the station is in someone's home, every later phase reaches it as an update.
This has to work, with a safe way back, before more features are built.

**Depends on:** Phase 5 (updates must survive a power cut), Phase 3 (update errors use the message catalog).

**Requirements**
- Updates come from versioned release archives, for example GitHub releases of this folder,
  checked with a SHA-256 checksum. The Pi never runs `git pull` on live code.
- Each update installs into a new folder and only then switches over. If the service isn't
  healthy within 2 minutes, it switches back automatically.
- Operating-system security updates install automatically, without upgrading to a new OS version.
- The owner can download their settings as a file and restore them later. Saved WiFi
  networks are included, so the file must be treated as secret.

**Steps**
- [ ] Add a version number: `epaper_station/__init__.py` `__version__`, shown on the Status page.
- [ ] Change the install layout to `/opt/epaper_clock/releases/<version>/`, with `/opt/epaper_clock/current` pointing to the active one. `config.json` moves to `/opt/epaper_clock/` (shared by all releases); update `settings.PROJECT_DIR` to match.
- [ ] Add `epaper_station/updater.py` with `check()`, `download(version)`, `apply(version)` and `rollback()`. `apply` runs the installer's `install_app` step against the new release folder, switches `current` over, restarts the service, and waits for `/login` to answer.
- [ ] Status page: show "Update available: v1.3 (what's new…)" with an "Install update" button, and a "Check every night" setting.
- [ ] Installer: install and turn on `unattended-upgrades` with security updates only.
- [ ] Settings page: "Download backup" (a JSON file with settings and saved networks, admin password hash removed) and "Restore from backup" (upload, then confirm).

**Testing**
- [ ] Unit: the updater, run on a temporary folder, switches `current` and rolls back when the health check fails. A download with a bad checksum is rejected.
- [ ] Unit: backup and restore round-trip, and a backup never contains `admin_password_hash`.
- [ ] On Pi: update to a release you broke on purpose; it rolls back by itself and the Status page explains what happened. Pull the power during an update and confirm the station still boots on one of the two versions.

**Expected outcome:** the owner presses "Install update" (or does nothing, with nightly
updates on) and gets new features safely. A failed update fixes itself.

---

## Phase 7: "Something's wrong" alerts to the owner's phone

**Why now:** with the message catalog (Phase 3) and the health checks from Phases 5 and 6 in
place, problems can be sent to the owner, or to you as their helper, instead of going unnoticed.

**Depends on:** Phase 3, Phase 6.

**Requirements**
- Delivery through ntfy (free phone app; the station POSTs to `https://ntfy.sh/<topic>`), with
  email by SMTP as an option.
- Alerts for: offline for more than 24 h (sent once the station is back online), sensor
  failing for more than 1 h, weather service unreachable for more than 6 h, update rolled back,
  SD card errors.
- No more than one alert per problem per day, and a "Fixed" follow-up when it clears.
- The ntfy topic name acts as a password. Generate a long random one.

**Steps**
- [ ] Add `epaper_station/alerts.py` with `send(code)`, keeping a per-code "last sent" record in `/run`, plus a short daily summary stored in `config.json` so the daily limit survives reboots.
- [ ] Settings page: an "Alerts" section with a generated topic and a QR code to subscribe in the ntfy app (server-side SVG; no CDN). Also "Send a test alert" and optional email fields.
- [ ] Hook the alerts into `network_monitor` (offline duration), `render` (sensor and weather failures) and `updater` (rollbacks).

**Testing**
- [ ] Unit: the daily limit, the "Fixed" follow-up, and a queued "was offline for 26 hours" alert after reconnecting (fake clock, fake HTTP).
- [ ] On Pi: pull the sensor wire and get one phone alert within about an hour; reconnect it and get "Fixed".

**Expected outcome:** problems are noticed and explained on a phone before the owner has to call anyone.

---

## Phase 8: Printed setup card with a WiFi QR code

**Why now:** the hotspot name and password and the button gestures (Phase 4) are final, so a
card printed now stays correct for the life of the device.

**Depends on:** Phase 4.

**Requirements**
- A one-page printable card (HTML that is ready to print, or PDF) with:
  - a WiFi QR code (`WIFI:T:WPA;S:<ssid>;P:<psk>;;`, which phone cameras understand)
  - the hotspot name and password in large type
  - the setup address
  - the button gestures
  - "Safe to unplug" instructions
  - the station's serial (the last 4 characters of its MAC address)
- Generated on the Pi: `python3-qrcode` from apt, written as SVG, with no internet needed.

**Steps**
- [ ] Add `epaper_station/setup_card.py`, which renders `templates/setup_card.html` with the QR code as inline SVG.
- [ ] Status page: a "Print setup card" link, for the logged-in owner only.
- [ ] Installer: write `/opt/epaper_clock/setup-card.html` and print its path in the summary.
- [ ] Optional: a smaller sticker version to put on the back of the station.

**Testing**
- [ ] Unit: the QR text is correct, including escaping of `;`, `,`, `:` and `\` in names and passwords.
- [ ] Manual: print the card and scan the QR with an iPhone and an Android phone. Both join the hotspot and open the setup page.

**Expected outcome:** setting up a new home is "scan the card, pick your WiFi". Nothing has to be typed.

---

## Phase 9: Display icons and a new layout: forecast, sun, moon

**Why now:** this is the most-enjoyed feature, and the data comes free from Phase 1. It comes
after the reliability phases because it changes the screen the most.

**Depends on:** Phase 1 (daily data), Phase 2 (Pillow renderer and icons), Phase 3 (message area), Phase 6 (so it can be delivered as an update).

**Requirements**
- The screen is drawn on the Pi with Pillow (Phase 2). Icons are PNG files in `assets/display/`
  and any font size works.
- Screen limits: 800×480, black and white. Grey levels only with a full refresh, so keep areas
  that change every minute pure black and white.
- Lay out areas that change at different rates (clock, current weather, indoor, forecast) as
  separate boxes, so a minute tick partially refreshes only the clock.
- New content:
  - today's high and low, and chance of rain or snow
  - a 3-day forecast (day name, small icon, high and low)
  - sunrise, sunset and day length, with the change since yesterday ("+4 min")
  - moon phase (worked out locally; no API needed)
  - an indoor panel with temperature, humidity, CO₂ and pressure

**Steps**
- [ ] Draw a layout mockup first (a 1:1 PNG, made with the real renderer) and agree on it.
- [ ] Make the icon set: small forecast icons (about 64 px), 8 moon phases, and sunrise/sunset glyphs. Add them to `assets/display/` and list their source and licence in its `README`.
- [ ] Extend `weather.py` with `daily` (max, min, precipitation probability, weather code, sunrise, sunset) and `past_days=1` for yesterday's day length.
- [ ] Add `epaper_station/astronomy.py` with `moon_phase(date)` returning a phase index 0–7 and a name.
- [ ] Rework `render.py` with `draw_forecast()`, `draw_sun()` and `draw_moon()`. Keep the hotspot screen and messages working.

**Testing**
- [ ] Unit: moon phase on known dates (for example new and full moons in 2026), day-length change, and parsing the daily data.
- [ ] Unit: the render test checks that every new string fits in its box (Pillow font metrics), that a minute tick only refreshes the clock box, and that the hotspot and error screens still draw.
- [ ] Manual: photograph the screen in each state (normal, offline using cached data, hotspot, error) and compare with the mockup.

**Expected outcome:** at a glance the owner sees now, today, the next 3 days, their daylight
and the air indoors.

---

## Phase 10: Weather warnings banner

**Why now:** this reuses Phase 9's layout and Phase 1's coordinates, and it's high value for safety.

**Depends on:** Phase 9.

**Requirements**
- US: National Weather Service alerts (`https://api.weather.gov/alerts/active?point=<lat>,<lon>`).
  The service requires a `User-Agent` header that identifies the app and includes a contact.
  Outside the US: hide the feature (Open-Meteo has no warnings).
- Show the most severe active warning as a bold banner across the top half of the screen
  (for example "WINTER STORM WARNING until 6 PM Tue"). Warnings take priority over normal
  messages but not over the hotspot setup screen.
- Show the full warning text on the web page's Status page.

**Steps**
- [ ] Add `epaper_station/alerts_nws.py` with `active(lat, lon)`, sorted by severity, cached for 10 minutes.
- [ ] `render.py`: `draw_warning_banner()`, white text on a filled black block (Pillow) so it stands out. A new or cleared warning triggers a full refresh, so the banner is drawn cleanly.
- [ ] Optional: send a Phase 7 phone alert when a new Warning-level alert starts.

**Testing**
- [ ] Unit: parse saved NWS sample responses (none, one, several), choose the most severe, and format the end time in the station's time zone.
- [ ] Manual: point the station at a location that currently has an alert and check the banner.

**Expected outcome:** the owner sees severe-weather warnings without opening an app.

---

## Phase 11: Night mode

**Why now:** small and self-contained. It comes after Phase 9 because the new layout decides
what a quiet overnight screen looks like.

**Depends on:** Phase 9.

**Requirements**
- Quiet hours (default 11 pm to 6 am, set on the Settings page): no full refreshes, because
  they visibly flash, and update every 15 minutes instead of every minute, to cut ghosting
  and panel wear. One full refresh runs when quiet hours end.
- Network changes, button presses and new warnings still refresh straight away.

**Steps**
- [ ] Settings: add `quiet_start`, `quiet_end` and `quiet_interval_min`.
- [ ] `render.py`: the cron run exits early during quiet hours unless the minute is a multiple of the interval, and skips the hourly full refresh. Add a `--force` flag, and make `manager.trigger_render()` always pass it.
- [ ] Optional: during quiet hours, show the time without minutes ("about 2 AM") so a stale clock isn't misleading.

**Testing**
- [ ] Unit: the skip/draw decision across midnight (for example 23:00–06:00), with `--force` overriding it; no full refresh during quiet hours, and one at the end.
- [ ] On Pi: overnight, the screen updates 4 times an hour without flashing, and pressing the button refreshes it at once.

**Expected outcome:** no flashing screen in a dark bedroom, and less wear on the display.

---

## Phase 12: History, trends, pressure trend and comfort hints

**Why now:** stored readings are needed for trends, charts and the pressure trend.
Phase 5's write-reduction rules decide how this data is stored.

**Depends on:** Phase 2 (CO₂ and pressure readings), Phase 5 (SD-card-friendly storage), Phase 9
(room on the screen for trend arrows).

**Requirements**
- Store a reading every 10 minutes (indoor temperature, humidity, CO₂ and pressure, outdoor
  temperature and humidity) and keep 1 year. Buffer the readings in `/run`, and write them to SQLite in
  `/opt/epaper_clock/history.db` once an hour, to limit SD card writes.
- Screen: rising/falling arrows next to the temperatures, and today's indoor low and high.
- Web page: day, week and month charts, drawn on the station as inline SVG (no chart libraries
  from the internet).
- Comfort hints with plain advice, for example "Indoor air is very dry (18%). A humidifier
  would help.", "Indoor temperature dropped 10° in 2 hours. Check the heating." and "CO₂ is
  1,400 ppm. Open a window for a few minutes." (thresholds around 1,000 and 1,500 ppm).
- Pressure trend in plain language: "Pressure falling fast: weather changing" (a drop of more
  than 3 hPa in 3 hours).

**Steps**
- [ ] Add `epaper_station/history.py` with `record()`, `flush()`, `trend(series, hours)` and `range(series, since)`.
- [ ] `manager.py`: record every 10 minutes and flush every hour and on shutdown, using the Phase 4 shutdown path.
- [ ] Add `epaper_station/comfort.py` with rule-based hints, each tied to a Phase 3 catalog message, including the CO₂ and pressure-trend rules.
- [ ] Web: a `/history` page with server-drawn SVG line charts, and a CSV download.
- [ ] Settings: let the owner turn hints on or off and adjust the dry/humid and CO₂ thresholds.

**Testing**
- [ ] Unit: buffer/flush behaviour, trend calculation, rolling off data older than 1 year, and each comfort rule (including CO₂ and the pressure trend) at the edges of its range.
- [ ] Unit: the SVG chart handles gaps (offline periods) and a single data point.
- [ ] On Pi: after 48 h the charts look right (including CO₂ and pressure), and `iotop` shows only the hourly writes.

**Expected outcome:** the owner can see how their home's temperature, humidity and air change
over time, gets gentle, useful hints, and a "weather is changing" warning from the station's
own pressure sensor.

---

## Phase 13: Personal touches

**Why now:** these are layout choices on top of Phase 9 and settings on top of Phase 1. They
come late because they multiply the screen states to test.

**Depends on:** Phase 9.

**Requirements**
- A 12- or 24-hour clock.
- Birthday, holiday and event countdowns ("Grandma's visit in 3 days").
- A choice of which panels to show (forecast, sun/moon, indoor, history arrows).
- A second location (for example a cabin) shown in turn with the home location, using Phase 1's search.

**Steps**
- [ ] Settings: add `clock_24h`, `countdowns` (a list of name and date), `panels` (a list) and `locations` (up to 2).
- [ ] `render.py`: a panel layout that skips turned-off panels and moves the rest up. On alternate refreshes, swap the outdoor section to the second location.
- [ ] Web: a "Display" settings page with a preview image drawn on the station (the Phase 2 renderer already produces the image sent to the panel; render it with the unsaved settings and serve it as a PNG).

**Testing**
- [ ] Unit: every combination of panels draws without overlapping (compare the boxes the renderer lays out), countdown wording ("today", "tomorrow", "in N days"), and swapping between two locations.
- [ ] Manual: check the preview image matches the real screen.

**Expected outcome:** the station feels like the owner's own. They choose what it shows and see a preview before saving.

---

## Phase 14: Messages from family

**Why now:** this needs the message area (Phase 3), the layout (Phase 9) and, to work from
outside the home, the ntfy link from Phase 7.

**Depends on:** Phase 7, Phase 9.

**Requirements**
- On the home network: a "Send a message" box on the web page.
- From anywhere: family members post to a separate ntfy topic for incoming messages, which the
  station subscribes to. It needs a different topic from the alerts one, kept secret.
- Messages show for a chosen time (default 24 h). The owner can clear them with a short
  button press; this moves "refresh" to a double press, so update Phase 4's gestures and the
  Phase 8 card.
- Length limit, and text checked against the characters the display font has. Unsupported characters such as emoji are
  removed or replaced, with a preview of how the message will look.

**Steps**
- [ ] Add `epaper_station/family_messages.py` with `post(text, sender, hours)`, `active()`, `clear()`, plus an ntfy listener thread in `manager.py`.
- [ ] `render.py`: a message panel that takes over the forecast box while a message is showing.
- [ ] Web: a message page with history and a "Clear" button. Settings: the incoming topic as a QR code for family members' phones.

**Testing**
- [ ] Unit: expiry, character clean-up, the length limit, and the listener reconnecting after the network drops.
- [ ] Manual: send a message from a phone on mobile data; it appears within a minute.

**Expected outcome:** family can put a smile on the screen from anywhere. This turns the station into something personal.

---

## Phase 15: Aurora forecast

**Why now:** a small, fun extra that uses Phase 9's layout, Phase 1's coordinates and Phase 7
alerts. It comes late because it only suits owners in the far north.

**Depends on:** Phase 9.

**Requirements**
- NOAA Space Weather Prediction Center Kp-index forecast (for example
  `https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json`; check that
  the address still works before building on it).
- Only offered when the station's latitude makes aurora plausible (roughly 55°N or more;
  Wasilla is about 61.6°N). Off by default elsewhere.
- Show a line such as "Aurora: likely tonight (Kp 5)" in the evening hours. Optional phone alert from Phase 7.

**Steps**
- [ ] Add `epaper_station/aurora.py` with `tonight(lat)`, returning a level (none / possible / likely) based on Kp and latitude, cached for 1 hour.
- [ ] `render.py`: an aurora line in the sun/moon panel, shown only after sunset.
- [ ] Settings: an on/off switch and the phone alert option.

**Testing**
- [ ] Unit: parse saved SWPC samples, apply the Kp/latitude thresholds, and check the line only shows after sunset.

**Expected outcome:** owners in the north find out when to look up.
