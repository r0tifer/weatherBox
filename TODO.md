# TODO: making the weather station easy to own

Ideas for turning the station into something a non-technical person enjoys owning and never
needs help with. The phases are in order of operations: each one builds on the ones before it.
Some phases come early because they stop problems or support calls that would otherwise get
worse as features are added. Other phases are early because later features depend on them.

| Phase | Theme | Area |
|------:|-------|------|
| 0 | Validate the current build on the Pi | Foundation |
| 1 | Weather without an API key, plus town-name search | Setup |
| 2 | Plain-language status messages | Setup |
| 3 | Button gestures, safe shutdown, factory reset | Reliability |
| 4 | Power-cut and SD-card protection, watchdog | Reliability |
| 5 | One-click updates, backup and restore | Reliability |
| 6 | "Something's wrong" alerts to the owner's phone | Reliability |
| 7 | Printed setup card with a WiFi QR code | Setup |
| 8 | Display icons and a new layout: forecast, sun, moon | Enjoyment |
| 9 | Weather warnings banner | Enjoyment |
| 10 | Night mode | Enjoyment |
| 11 | History, trends and comfort hints | Enjoyment |
| 12 | Personal touches | Enjoyment |
| 13 | Messages from family | Enjoyment |
| 14 | Aurora forecast | Enjoyment |
| 15 | BME280 sensor and pressure trend | Hardware |

---

## Ground rules for every phase

- [ ] All existing tests still pass: `python3 -m unittest discover -s tests -t .`
- [ ] New logic has unit tests that use the stubs in `tests/stubs/` and need no Pi hardware.
- [ ] The web app loads nothing from the internet (no CDNs), because the hotspot has no internet.
- [ ] `install.sh` stays safe to run again, and it migrates existing installs: settings are
      kept and new keys get defaults in `epaper_station/settings.py` `DEFAULTS`.
- [ ] Anything the owner sees, on screen or on the web page, uses plain language. After
      Phase 2 that means going through the message catalog.
- [ ] Network calls have timeouts, and a failed call never blanks the screen.
- [ ] `README.md` is updated in the same change.
- [ ] Each phase ends with its on-Pi checks, run on real hardware.

---

## Phase 0: Validate the current build on the Pi

**Why first:** the WiFi hotspot, web app and automated installer have only been tested with
fakes. Every later phase builds on them, so they have to be proven on real hardware first.

**Requirements**
- A Raspberry Pi 3 with a fresh Raspberry Pi OS Bookworm image, the Waveshare 4.3" display,
  the DHT22 sensor and a momentary push button on GPIO 17.
- A phone, the home WiFi network, and a second WiFi network (or a phone hotspot) for testing.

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

**Expected outcome:** a baseline proven on hardware. The known risks are the Pi 3's WiFi chip
in hotspot mode and `Adafruit_DHT` on Bookworm; each is either confirmed working or logged
as a bug.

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

## Phase 2: Plain-language status messages

**Why now:** the owner should never see raw errors like "HTTP Error 401". Every later phase
adds new things that can fail, so the message system has to exist before they do.

**Depends on:** Phase 1 (its new errors are the first to go into the catalog).

**Requirements**
- One catalog of messages. Each entry has a code, short screen text (fits the 380 px box at font 32),
  a longer explanation for the web page, and a suggested action.
- Technical detail still goes to the journal and to the Status page under "Details", never to the screen.
- The screen shows the settings address now and then, and includes the IP address, because Android often can't open `.local` names.

**Steps**
- [ ] Add `epaper_station/messages.py` with entries such as `NO_INTERNET`, `WEATHER_SERVICE_DOWN`, `SENSOR_FAILED`, `CLOCK_NOT_SYNCED`, `HOTSPOT_FAILED`, `WIFI_PASSWORD_WRONG` and `PLACE_NOT_SET`.
- [ ] Change `render.get_weather()`, `network_monitor` and `webapp` to raise or publish message codes instead of exception text.
- [ ] `runtime_state`: store `message_code` plus `detail`. The screen and the web page look up the text by code.
- [ ] Status page: a "What's wrong and what to do" card, with the technical detail tucked under a "Details" toggle.
- [ ] Screen: when there's nothing to report, show "Settings: http://<ip>" in the message box for one refresh out of every 10.
- [x] WiFi page: show the result of the last connection attempt and pre-select a network that failed (done; `last_connect` in `runtime_state`). Move its wording into the catalog with the rest.

**Testing**
- [ ] Unit: every code has text that fits the screen box. Measure with `Screen.get_text_width`; assert at most 2 lines.
- [ ] Unit: no exception text reaches `draw_messages()`. Feed in errors and check the screen shows only catalog text.
- [ ] On Pi: unplug the router and confirm the screen says "Can't reach the internet. Check that your router is on."

**Expected outcome:** every problem on the screen comes with a plain explanation and what to do about it.

---

## Phase 3: Button gestures, safe shutdown, factory reset

**Why now:** pulling the plug is the most likely way an owner damages the SD card. A
shutdown gesture is cheap and has to exist before Phase 4 and before the printed card in Phase 7.

**Depends on:** Phase 2 (the gestures show catalog messages).

**Requirements**
- One button on GPIO 17, already wired. Gestures:
  - short press: refresh the screen
  - hold 5 s: WiFi setup (hotspot), as today
  - hold 10 s: shut down
  - hold 20 s: factory reset
- The screen confirms each action as it happens. Shutting down ends on a screen that says
  "Safe to unplug"; e-paper keeps the image with no power.
- A factory reset asks for confirmation (press again within 10 s). It clears saved WiFi
  networks, the admin password and settings, but keeps the hotspot name and password, so the
  printed card from Phase 7 stays valid.

**Steps**
- [ ] Replace `start_button()` in `manager.py` with a gesture handler. Use gpiozero `when_held` with `hold_repeat=True` and track how long the button has been held, so the screen can count up through "Release now for: WiFi setup / Shut down / Reset".
- [ ] Add `render.py --message CODE`, which draws a full-screen notice for shutting down, "Safe to unplug" and reset confirmation.
- [ ] Add `netctl.forget_all_networks()` and `settings.factory_reset()` (which keeps `hotspot_ssid`, `hotspot_psk` and `secret_key`).
- [ ] Shutdown: draw the "Safe to unplug" screen, then call `netctl.shutdown()`.
- [ ] Status page: add "Shut down" (already there) and "Factory reset" (behind a confirmation).

**Testing**
- [ ] Unit: the gesture handler, with a fake clock and fake button, maps each hold length to the right action. Releasing early does nothing.
- [ ] Unit: factory reset clears the right keys and keeps the hotspot ones.
- [ ] On Pi: each gesture works. After a shutdown the screen reads "Safe to unplug" with the power removed.

**Expected outcome:** the owner can turn the station off safely, start WiFi setup or reset it
using only the button, and the screen guides them through each.

---

## Phase 4: Power-cut and SD-card protection, watchdog

**Why now:** a corrupted SD card ends ownership for a non-technical person. This has to be in
place before the station goes into someone's home.

**Depends on:** Phase 3 (safe shutdown covers the planned power-offs).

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
- [ ] Optional: a nightly check that warns, through Phase 6 alerts, when the SD card reports errors (`dmesg` / `journalctl -k` for mmc errors).

**Testing**
- [ ] Unit: settings and keyfile writes call `fsync`. Patch `os.fsync` and assert it was called.
- [ ] On Pi: run `sudo iotop -oa` for 30 minutes with the station idle; almost nothing is written to the SD card.
- [ ] On Pi: pull the power 10 times during normal running and during a settings save. Each boot works and `config.json` is valid.
- [ ] On Pi: `sudo sh -c 'echo c > /proc/sysrq-trigger'` (forces a kernel crash). The watchdog reboots the Pi on its own.

**Expected outcome:** the station survives being unplugged at any moment and recovers from
freezes with no help from the owner.

---

## Phase 5: One-click updates, backup and restore

**Why now:** once the station is in someone's home, every later phase reaches it as an update.
This has to work, with a safe way back, before more features are built.

**Depends on:** Phase 4 (updates must survive a power cut), Phase 2 (update errors use the message catalog).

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

## Phase 6: "Something's wrong" alerts to the owner's phone

**Why now:** with the message catalog (Phase 2) and the health checks from Phases 4 and 5 in
place, problems can be sent to the owner, or to you as their helper, instead of going unnoticed.

**Depends on:** Phase 2, Phase 5.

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

## Phase 7: Printed setup card with a WiFi QR code

**Why now:** the hotspot name and password and the button gestures (Phase 3) are final, so a
card printed now stays correct for the life of the device.

**Depends on:** Phase 3.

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

## Phase 8: Display icons and a new layout: forecast, sun, moon

**Why now:** this is the most-enjoyed feature, and the data comes free from Phase 1. It comes
after the reliability phases because it changes the screen the most.

**Depends on:** Phase 1 (daily data), Phase 2 (message area), Phase 5 (so it can be delivered as an update).

**Requirements**
- The display can only draw images stored in its own flash memory. Each new icon has to be
  copied to the display's microSD card and loaded once (`Screen.load_pic()`, see the commented
  block in `render.py`). Use the same format as the existing icons: check one with `file`, and
  keep names short and uppercase like `SCTCLDS.BMP`.
- Screen limits: 800×600, 4 grey levels, fonts 32/48/64 only, text must be GB2312-encodable.
- New content:
  - today's high and low, and chance of rain or snow
  - a 3-day forecast (day name, small icon, high and low)
  - sunrise, sunset and day length, with the change since yesterday ("+4 min")
  - moon phase (worked out locally; no API needed)

**Steps**
- [ ] Draw a layout mockup first (a 1:1 PNG) and agree on it. The empty lower-right box is the planned home for the forecast.
- [ ] Make the icon set: small forecast icons (about 64 px), 8 moon phases, and sunrise/sunset glyphs. Add them to a new `assets/display/` folder with a `README` describing the format and how to load them.
- [ ] Add `scripts/load_display_assets.md` (or a helper): copy the files to the display's SD card, run `load_pic` once, and check by drawing each one.
- [ ] Extend `weather.py` with `daily` (max, min, precipitation probability, weather code, sunrise, sunset) and `past_days=1` for yesterday's day length.
- [ ] Add `epaper_station/astronomy.py` with `moon_phase(date)` returning a phase index 0–7 and a name.
- [ ] Rework `render.py` with `draw_forecast()`, `draw_sun()` and `draw_moon()`. Keep the hotspot screen and messages working.

**Testing**
- [ ] Unit: moon phase on known dates (for example new and full moons in 2026), day-length change, and parsing the daily data.
- [ ] Unit: the render test checks that every new string fits in its box (`get_text_width`), and that the hotspot and error screens still draw.
- [ ] Manual: photograph the screen in each state (normal, offline using cached data, hotspot, error) and compare with the mockup.

**Expected outcome:** at a glance the owner sees now, today, the next 3 days and their daylight.

---

## Phase 9: Weather warnings banner

**Why now:** this reuses Phase 8's layout and Phase 1's coordinates, and it's high value for safety.

**Depends on:** Phase 8.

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
- [ ] Driver: the banner needs a filled block, and `waveshare_epaper.py` has no fill command today. Check the Waveshare 4.3" command list for a filled-rectangle command and add it as `Screen.fill_rect()`. If there isn't one, draw the banner as thick border lines with large text instead.
- [ ] `render.py`: `draw_warning_banner()`, drawn in light text on a dark block (`set_color` plus `fill_rect`) so it stands out.
- [ ] Optional: send a Phase 6 phone alert when a new Warning-level alert starts.

**Testing**
- [ ] Unit: parse saved NWS sample responses (none, one, several), choose the most severe, and format the end time in the station's time zone.
- [ ] Manual: point the station at a location that currently has an alert and check the banner.

**Expected outcome:** the owner sees severe-weather warnings without opening an app.

---

## Phase 10: Night mode

**Why now:** small and self-contained. It comes after Phase 8 because the new layout decides
what a quiet overnight screen looks like.

**Depends on:** Phase 8.

**Requirements**
- Quiet hours (default 11 pm to 6 am, set on the Settings page): refresh every 15 minutes
  instead of every minute, because each full refresh visibly flashes.
- Network changes, button presses and new warnings still refresh straight away.

**Steps**
- [ ] Settings: add `quiet_start`, `quiet_end` and `quiet_interval_min`.
- [ ] `render.py`: the cron run exits early during quiet hours unless the minute is a multiple of the interval. Add a `--force` flag, and make `manager.trigger_render()` always pass it.
- [ ] Optional: during quiet hours, show the time without minutes ("about 2 AM") so a stale clock isn't misleading.

**Testing**
- [ ] Unit: the skip/draw decision across midnight (for example 23:00–06:00), with `--force` overriding it.
- [ ] On Pi: overnight, the screen refreshes 4 times an hour, and pressing the button refreshes it at once.

**Expected outcome:** no flashing screen in a dark bedroom, and less wear on the display.

---

## Phase 11: History, trends and comfort hints

**Why now:** stored readings are needed for trends, charts and Phase 15's pressure trend.
Phase 4's write-reduction rules decide how this data is stored.

**Depends on:** Phase 4 (SD-card-friendly storage), Phase 8 (room on the screen for trend arrows).

**Requirements**
- Store a reading every 10 minutes (indoor temperature and humidity, outdoor temperature and
  humidity) and keep 1 year. Buffer the readings in `/run`, and write them to SQLite in
  `/opt/epaper_clock/history.db` once an hour, to limit SD card writes.
- Screen: rising/falling arrows next to the temperatures, and today's indoor low and high.
- Web page: day, week and month charts, drawn on the station as inline SVG (no chart libraries
  from the internet).
- Comfort hints with plain advice, for example "Indoor air is very dry (18%). A humidifier
  would help." and "Indoor temperature dropped 10° in 2 hours. Check the heating."

**Steps**
- [ ] Add `epaper_station/history.py` with `record()`, `flush()`, `trend(series, hours)` and `range(series, since)`.
- [ ] `manager.py`: record every 10 minutes and flush every hour and on shutdown, using the Phase 3 shutdown path.
- [ ] Add `epaper_station/comfort.py` with rule-based hints, each tied to a Phase 2 catalog message.
- [ ] Web: a `/history` page with server-drawn SVG line charts, and a CSV download.
- [ ] Settings: let the owner turn hints on or off and adjust the dry/humid thresholds.

**Testing**
- [ ] Unit: buffer/flush behaviour, trend calculation, rolling off data older than 1 year, and each comfort rule at the edges of its range.
- [ ] Unit: the SVG chart handles gaps (offline periods) and a single data point.
- [ ] On Pi: after 48 h the charts look right, and `iotop` shows only the hourly writes.

**Expected outcome:** the owner can see how their home's temperature and humidity change over
time, and gets gentle, useful hints.

---

## Phase 12: Personal touches

**Why now:** these are layout choices on top of Phase 8 and settings on top of Phase 1. They
come late because they multiply the screen states to test.

**Depends on:** Phase 8.

**Requirements**
- A 12- or 24-hour clock.
- Birthday, holiday and event countdowns ("Grandma's visit in 3 days").
- A choice of which panels to show (forecast, sun/moon, indoor, history arrows).
- A second location (for example a cabin) shown in turn with the home location, using Phase 1's search.

**Steps**
- [ ] Settings: add `clock_24h`, `countdowns` (a list of name and date), `panels` (a list) and `locations` (up to 2).
- [ ] `render.py`: a panel layout that skips turned-off panels and moves the rest up. On alternate refreshes, swap the outdoor section to the second location.
- [ ] Web: a "Display" settings page with a preview image drawn on the station (use the render logic to produce a PNG, through a fake `Screen` that draws with Pillow).

**Testing**
- [ ] Unit: every combination of panels draws without overlapping (compare the boxes drawn in the fake `Screen`), countdown wording ("today", "tomorrow", "in N days"), and swapping between two locations.
- [ ] Manual: check the preview image matches the real screen.

**Expected outcome:** the station feels like the owner's own. They choose what it shows and see a preview before saving.

---

## Phase 13: Messages from family

**Why now:** this needs the message area (Phase 2), the layout (Phase 8) and, to work from
outside the home, the ntfy link from Phase 6.

**Depends on:** Phase 6, Phase 8.

**Requirements**
- On the home network: a "Send a message" box on the web page.
- From anywhere: family members post to a separate ntfy topic for incoming messages, which the
  station subscribes to. It needs a different topic from the alerts one, kept secret.
- Messages show for a chosen time (default 24 h). The owner can clear them with a short
  button press; this moves "refresh" to a double press, so update Phase 3's gestures and the
  Phase 7 card.
- Length limit, and text checked for GB2312 support. Unsupported characters such as emoji are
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

## Phase 14: Aurora forecast

**Why now:** a small, fun extra that uses Phase 8's layout, Phase 1's coordinates and Phase 6
alerts. It comes late because it only suits owners in the far north.

**Depends on:** Phase 8.

**Requirements**
- NOAA Space Weather Prediction Center Kp-index forecast (for example
  `https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json`; check that
  the address still works before building on it).
- Only offered when the station's latitude makes aurora plausible (roughly 55°N or more;
  Wasilla is about 61.6°N). Off by default elsewhere.
- Show a line such as "Aurora: likely tonight (Kp 5)" in the evening hours. Optional phone alert from Phase 6.

**Steps**
- [ ] Add `epaper_station/aurora.py` with `tonight(lat)`, returning a level (none / possible / likely) based on Kp and latitude, cached for 1 hour.
- [ ] `render.py`: an aurora line in the sun/moon panel, shown only after sunset.
- [ ] Settings: an on/off switch and the phone alert option.

**Testing**
- [ ] Unit: parse saved SWPC samples, apply the Kp/latitude thresholds, and check the line only shows after sunset.

**Expected outcome:** owners in the north find out when to look up.

---

## Phase 15: BME280 sensor and pressure trend

**Why last:** it's a hardware change and needs a trip to every station. The pressure trend
also needs Phase 11's history. Do it when a station is opened up anyway, or when the DHT22
stops working.

**Depends on:** Phase 11.

**Requirements**
- Replace the DHT22 (unreliable, and its `Adafruit_DHT` library is unmaintained) with a BME280
  on I²C (GPIO 2/3, address 0x76/0x77). It measures temperature, humidity and pressure.
- The installer turns on I²C (`dtparam=i2c_arm=on`) and installs the sensor library,
  preferring a Debian package over pip.
- Keep DHT22 support for stations not yet upgraded: detect the sensor when the station starts.
- Pressure trend in plain language: "Pressure falling fast: weather changing" (a drop of more than 3 hPa in 3 hours).

**Steps**
- [ ] Add `epaper_station/sensors.py` with `read_indoor()`: BME280 first, then DHT22, otherwise `None`. Move `render.read_indoor()` into it.
- [ ] Installer: turn on I²C, add the package, and stop installing `Adafruit_DHT` when a BME280 is detected.
- [ ] `history.py`: add a pressure series. `comfort.py`: add the pressure-trend rules.
- [ ] Update the README wiring section and the Phase 7 card text if the button pin changes. It shouldn't: I²C uses GPIO 2/3.

**Testing**
- [ ] Unit: sensor detection order with fake libraries, and the pressure-trend thresholds.
- [ ] On Pi: readings match a reference thermometer to within ±1°, and after 24 h the pressure chart and trend message appear.

**Expected outcome:** more reliable indoor readings, plus a genuinely useful "weather is
changing" hint drawn from the station's own sensor.
