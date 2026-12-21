# weatherBox build and owner's guide

Everything for building, installing, running and looking after a weatherBox. For what it is
and what it does, start with the [README](../README.md).

The station runs on a Raspberry Pi 3 Model B or Pi 4 with a Waveshare 7.5" e-Paper HAT (V2),
a BMP280 and an SCD41 sensor. It needs Raspberry Pi OS Bookworm or newer (it uses
NetworkManager). The Pi 3B's WiFi is 2.4 GHz only, so with a Pi 3B the home router needs a
2.4 GHz network.

## Contents

- [Parts](#parts)
- [Wiring](#wiring)
  - [E-Ink display](#e-ink-display-waveshare-75-hat-v2)
  - [Sensors](#sensors-bmp280-and-scd41)
  - [Button](#button)
- [Install](#install)
- [First run](#first-run)
- [WiFi hotspot](#wifi-hotspot)
- [The screen](#the-screen)
- [Settings and secrets](#settings-and-secrets)
- [Upgrading an existing station](#upgrading-an-existing-station)
- [Automatic updates](#automatic-updates)
- [Remote help (Tailscale)](#remote-help-tailscale)
- [Data sources](#data-sources)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Development](#development)
- [Tested on hardware](#tested-on-hardware)

## Parts

| Part | Notes |
|------|-------|
| Raspberry Pi 4 Model B, or Pi 3 Model B | the Pi 4 fits the case the same way; the Pi 3B's WiFi is 2.4 GHz only |
| Official power supply | Pi 4: 5.1V 3A USB-C. Pi 3B: 5V 2.5A micro-USB. A weak supply causes resets and SD card damage |
| Waveshare 7.5" e-Paper HAT V2 (SKU 13504) | 800×480 black and white, SPI. Check the panel says V2 |
| Adafruit BMP280 (product 2651) | temperature and pressure; **no humidity** |
| SCD41 breakout (generic blue board) | CO₂, plus humidity; 3.3V only |
| Momentary push button (Adafruit 1490) | optional, for WiFi setup |

The Adafruit SEN6x QT adapter and its JST GH cable are not used.

## Wiring

Wire everything with the Pi powered off. Pin numbers below are the **physical pin numbers** on
the Pi's 40-pin header: pin 1 is the corner pin nearest the SD card slot, odd pins run along
the inside row and even pins along the outside (board edge) row.

Pi header, pins used (the same on the Pi 3 and Pi 4; looking down at the board, SD card end at the top):

```text
                          inside          outside
  Display VCC  (red)     [ 1] o   o [ 2]
  Sensor SDA   (white)   [ 3] o   o [ 4]
  Sensor SCL   (yellow)  [ 5] o   o [ 6]
                         [ 7] o   o [ 8]
  Sensor GND   (green)   [ 9] o   o [10]
  Display RST  (white)   [11] o   o [12]  Display PWR   (brown)
  Button                 [13] o   o [14]  Button GND
                         [15] o   o [16]
  Sensor VDD   (red)     [17] o   o [18]  Display BUSY  (purple)
  Display DIN  (blue)    [19] o   o [20]  Display GND   (black)
                         [21] o   o [22]  Display DC    (green)
  Display CLK  (yellow)  [23] o   o [24]  Display CS    (orange)
```

### E-Ink display (Waveshare 7.5" HAT V2)

The panel's ribbon plugs into the HAT's driver board. Mount the driver board next to the
panel and run its 20 cm cable to the Pi (the board can also sit straight on the header).
Don't bend the ribbon sharply at the panel edge.

| Display pin | Wire color | Pi pin                  |
|-------------|------------|-------------------------|
| VCC         | Red        | 1 (3.3V)                |
| GND         | Black      | 20                      |
| DIN         | Blue       | 19 (GPIO 10, SPI MOSI)  |
| CLK         | Yellow     | 23 (GPIO 11, SPI SCLK)  |
| CS          | Orange     | 24 (GPIO 8, SPI CE0)    |
| DC          | Green      | 22 (GPIO 25)            |
| RST         | White      | 11 (GPIO 17)            |
| BUSY        | Purple     | 18 (GPIO 24)            |
| PWR         | Brown      | 12 (GPIO 18)            |

Wire colors are those of the cable that comes with the Rev2.3 driver board. On that board,
set the **Display Config** switch to **B (0.47R)** and **Interface Config** to **0** (4-wire SPI).

`install.sh` turns SPI on; a reboot is needed before the display responds.

### Sensors (BMP280 and SCD41)

Both sensors share the I²C bus: join their four wires together and run them to the Pi.

| BMP280 pin | SCD41 pin | Wire color | Pi pin        |
|------------|-----------|------------|---------------|
| VIN        | VDD       | Red        | 17 (3.3V)     |
| GND        | GND       | Green      | 9             |
| SDI        | SDA       | White      | 3 (GPIO 2)    |
| SCK        | SCL       | Yellow     | 5 (GPIO 3)    |

On the Adafruit BMP280, leave 3Vo, SDO and CS unconnected. The STEMMA QT sockets aren't
used. Note the sensor wires use green for ground, not black.

> [!IMPORTANT]
> Power the SCD41 board from **3.3V only**. It has no regulator and its pull-ups go to VDD,
> so at 5V it would put 5V on the Pi's SDA and SCL pins. The Adafruit BMP280 copes with
> either, but use 3.3V for it too.

Mount the sensors on a side wall behind a few small vent holes, as far from the Pi as the box
allows (its heat raises the reading). `i2cdetect -y 1` should show `62` (SCD41) and `77`
(BMP280; `76` if its SDO pin is tied to GND).

The BMP280 gives the temperature on screen and the pressure. The SCD41 gives CO₂ and
humidity; because the SCD41 runs warmer than the room, its humidity is converted to the
BMP280's temperature. If one sensor is missing, the station shows what the other one can.

### Button

Momentary push button between pin 13 (GPIO 27) and pin 14 (GND). How long it is held picks
what it does; while it is held, the message box (lower right) counts up through the choices
("Release now for WiFi setup", "Release now to shut down", ...):

| Hold | Action |
|---|---|
| short press (under 5 s) | shows the station's address and network, e.g. "IP 10.0.1.126 on Home (weatherstation.local)", for a minute |
| 5 s | WiFi setup: starts the hotspot (see [WiFi hotspot](#wifi-hotspot)) |
| 10 s | shuts down; the screen ends on "Safe to unplug" (wait 20 seconds, then unplug) |
| 20 s | factory reset, after a second short press to confirm (see below) |

15 s is kept free for CO₂ calibration (roadmap Phase 4).

**Factory reset.** After a 20-second hold the screen says "Press the button again to erase
WiFi and settings. Wait to cancel." Press once more within 15 seconds to confirm; otherwise,
or with a long press, it says "Factory reset cancelled". A reset forgets every saved WiFi
network, the admin password, the town, units and other choices, and removes the cached
weather, location guess and trend history. It keeps the hotspot name and password and the
hardware settings (`button_gpio`, `rotate_180`, refresh settings). The station then restarts
and, with no network, starts its setup hotspot about 90 seconds later. **Factory reset** on
the Status page does the same. An Ethernet cable keeps the hotspot off, so unplug it first.

**Get ready to gift.** The Status page's **Get ready to gift** does the same reset, then
draws a welcome screen ("Hello! I'm your weatherBox." with an outline of the case's pixel cloud and three
setup steps) and shuts down instead of restarting. E-paper keeps the picture with no power,
so the station can be unplugged and wrapped. An optional note (up to 80 characters, e.g.
"Merry Christmas! Love, Mike") replaces the screen's bottom line. Plugged in again, the
station starts its setup hotspot as after any reset.

Change the pin with `button_gpio` in `config.json` (it takes the GPIO number,
not the pin number). GPIO 17, which older versions used, is now the display's RST pin, so a
setting of 17 is moved to 27 automatically.

## Install

On the Pi (Raspberry Pi OS Bookworm or newer, connected to the internet), run:

```sh
curl -fsSL https://github.com/r0tifer/weatherBox/releases/latest/download/get.sh | sudo bash
```

That downloads only the station software from the latest release (about 70 KB) rather than
this whole repository, checks it against the release's checksum, and runs its `install.sh`.
Options go after `bash -s --`:

```sh
curl -fsSL https://github.com/r0tifer/weatherBox/releases/latest/download/get.sh | sudo bash -s -- --reboot      # reboot by itself when needed
curl -fsSL https://github.com/r0tifer/weatherBox/releases/latest/download/get.sh | sudo bash -s -- --tailscale   # also set up remote help (see below)
curl -fsSL https://github.com/r0tifer/weatherBox/releases/latest/download/get.sh | sudo bash -s -- --version v1.2.0   # a specific release
```

If a `personal.json` (see [The screen](#the-screen)) is in the folder you run the command
from, it is installed too. Nothing needs to stay on the Pi afterwards: the station lives in
`/opt/epaper_clock`. A station that was installed from a `git clone` can delete that clone.

The one-line install needs a published release and a public repository (see
[Automatic updates](#automatic-updates)). To install an unreleased branch on a test station,
clone the repository and run `sudo station/install.sh` instead.

`install.sh` does everything needed on a fresh Raspberry Pi OS install, and is safe to run
again to update the station. It:

- installs the packages (Flask, gpiozero, Pillow, spidev, smbus2, DejaVu fonts,
  NetworkManager pieces, i2c-tools)
- turns on SPI (display), I²C (sensors) and the hardware watchdog in `config.txt`, under `[all]`, and loads the
  `i2c-dev` module at boot. The file is backed up as `config.txt.epaper-bak-<date>` before
  the first change. Lines that an install for the old 4.3" UART display added are left alone.
- copies the station to `/opt/epaper_clock/releases/<version>-<time>/`, points
  `/opt/epaper_clock/current` at it and creates the settings
- installs the `epaper-station` service (network monitor, sensors and web page), the cron job
  that redraws the screen every minute, the nightly update timer and the captive-portal DNS
  setting
- caps the system log, turns WiFi power saving off and turns on the hardware watchdog (see
  [Troubleshooting](#troubleshooting))
- checks the web page responds and, once the boot changes are active, draws the screen and
  reports which sensors it found
- prints the hotspot name and password; a log of the run is kept in
  `/var/log/epaper_clock_install.log`

Reboot once after the first install so SPI and I²C come on.

## First run

1. Open `http://<hostname>.local/` on the LAN, or join the hotspot (see
   [WiFi hotspot](#wifi-hotspot)).
2. Log in with the hotspot password shown on the screen (also printed by `install.sh`), then
   choose your own admin password.
3. Join your home WiFi network (or connect Ethernet), then open **Settings**. Search for your
   town or city, pick the matching region/country, and press **Save settings**. The clock's
   time zone is set automatically. Choose °F/mph or °C/m/s and the WiFi country as needed.

Until a town is chosen, the station guesses its location from its internet (IP) address, so
a new station shows local weather and time straight away. The guess is often the internet
provider's nearest city rather than the real town, so the screen says "Approximate location.
Choose your town in Settings." until a town is picked. The guess is looked up at most once a
day and is never saved as the town.

Town search needs internet access from the station; the setup pages themselves work offline.
Search choices expire after 30 minutes. Search again if a choice has expired.

## WiFi hotspot

The station starts the hotspot when:

- nothing connects within 90 seconds of boot,
- the network has been down for 5 minutes, or
- the button is held for 5 seconds, or **Start hotspot** is pressed on the Status page.

The screen then shows the hotspot name (`WeatherStation-XXXX`), its password, the address
`http://10.42.0.1` and which password logs in to the setup page: the same hotspot password
until an admin password has been chosen. Phones usually open the setup page by themselves after joining.

Pick your network, enter its password and press **Connect**. Your phone drops off the hotspot
at that point, because the Pi has a single WiFi radio; watch the station's screen for the
result. It shows "Connected to \<network\> \<address\>" or, if joining failed, turns the
hotspot back on. After a failure, rejoin the hotspot: the WiFi page explains what went wrong
and has the same network already selected, so you only need to fix the password.
Use **Add network manually** for hidden networks or WPA3-only networks that aren't in range yet.

While the hotspot is on, the station tries the saved networks again every 5 minutes (unless
someone is connected to the hotspot) and switches back as soon as one works or a cable is
plugged in. A hotspot started by the button or the Status page turns itself off 15 minutes
after the last page visit.

## The screen

The time sits across the top (12-hour with °F, 24-hour with °C), the outdoor weather in the
middle and the indoor readings at the lower left. The lower right box shows status messages,
such as "Weather as of 10:30" when the latest weather couldn't be fetched.

Arrows show which way the readings are heading: up (rising), right (steady) or down (falling).

- Next to the air pressure: the barometer's change over the last 3 hours. Steady means within
  0.02 inHg (about 0.7 hPa). Rising pressure usually brings fairer weather, falling pressure
  unsettled weather.
- Next to the outdoor and indoor temperatures: the change over the last hour (outdoor: 2 °F
  or 1 °C or more; indoor: 1 °F or 0.6 °C or more).

The readings are saved every 5 minutes to `/var/lib/epaper_clock/history.json` (the last 4
hours), so the arrows carry on after a restart. With less than an hour of readings, for example
on first start or after being unplugged for a while, there is no arrow yet.

When there is nothing to report, the box takes turns every 5 minutes between:

- the forecast: today's high, low and chance of rain or snow, and the next sunrise or sunset
  (from 6 PM it shows tomorrow's forecast)
- a word of the day or a quote of the day, on alternate days, from
  `station/epaper_station/data/daily.json`. Add or change entries there; keep quotes under about 90
  characters so they fit.
- a personal message instead of the word or quote, on dates listed in `personal.json`. Copy
  `station/personal.example.json` to `personal.json`, write messages by date (`"12-25":
  "Merry Christmas!"`), and run the install command from the folder that holds it to copy it
  to the station (or edit `/opt/epaper_clock/personal.json` directly). Updates never touch it.

The screen is redrawn every minute, but only the part that changed is refreshed, so the clock
ticks without the panel flashing. A full refresh (the panel flashes black and white for about
4 seconds) runs when the station starts, when it switches to or from the hotspot screen, and
once an hour to clear ghosting. Weather is fetched every 10 minutes.

Three settings in `config.json` tune the screen:

- `full_refresh_minutes` (default 60): how often a full refresh clears ghosting.
- `partial_refresh` (default `true`): set it to `false` if partial updates leave the panel
  garbled. The screen then only updates every 5 minutes, with a full refresh each time.
- `rotate_180` (default `false`): turns the picture upside down, for a case that mounts the
  panel with its ribbon cable at the top (such as the picture-frame case).

## Settings and secrets

`/opt/epaper_clock/config.json` holds the location settings, the hotspot password and the
admin password hash. It is readable by root only and is ignored by git.
`config.example.json` shows the format. Location is stored as `place_name`, `latitude`,
`longitude` and `timezone`. OpenWeatherMap keys and the `OWM_API_KEY` environment variable
are no longer used.

**Forgot the admin password?** Delete the `admin_password_hash` line from `config.json`; the
hotspot password works again on the next login.

## Upgrading an existing station

Stations update themselves (see [Automatic updates](#automatic-updates)). To update by
hand, run the [install command](#install) again. Existing passwords, units and other settings are retained (a button on
GPIO 17 moves to GPIO 27, see [Button](#button)). The old
city and ZIP (including an existing `geo_ip.json`) are resolved when the station next has
internet.

- A unique matching city and ZIP is required; ambiguous results show "Choose your town in
  Settings." Select your town there to finish migration.
- Temporary lookup failures retry on subsequent online refreshes.
- Existing cached weather remains available during migration.

A failed weather request keeps the last reading with "Weather as of"; changing town or units
prevents readings from the previous selection being reused. No location is preselected on a
fresh install. Daily forecasts are fetched for later features but are not displayed yet.

## Automatic updates

Every station updates itself from this repository's GitHub releases, so a station you've
given away needs nothing from its owner.

**To ship an update to every station:** on GitHub, open **Actions → Release → Run workflow**,
leave **patch** selected (or pick minor/major, or type an exact version such as `1.2.0`), and
press **Run workflow**. It runs the tests, tags the commit, creates the release and attaches
`weatherbox-<version>.tar.gz`, its `.sha256` file and `get.sh` (the one-line installer). The
archive holds only what is in `station/`. If the tests fail, nothing is released and no
station updates. Each station picks it up the next night between 3 and 5 AM.

The workflow only runs when you press that button (or publish a release by hand under
**Releases → Draft a new release**, which gets the same files attached). Pushes, pull
requests, merges and branch changes never make a release.

On each station, `epaper-update.timer` runs `python3 -m epaper_station.updater run`, which:

1. asks GitHub for the latest release (drafts and pre-releases are ignored) and stops if it
   isn't newer than the installed version,
2. downloads the archive, checks it against the `.sha256` file, and runs its
   `install.sh --update`. That installs the new version into its own folder under
   `releases/` and switches `current` to it in one step, so a power cut leaves either the old
   or the new version. `config.json` sits outside the release folders and is never touched,
3. waits up to 2 minutes for the service to run and the web page to answer (and checks it
   still answers 20 seconds later), and
4. if it doesn't, runs the previous version's own `install.sh --activate` to switch back.
   That version is then skipped until a newer release comes out.

The last three versions stay installed. The Status page shows the version, what the last
update did, and a **Check for updates** button.

Settings in `config.json`:

- `auto_update` (default `true`): set to `false` to stop the nightly updates (for example on
  your own test station).
- `update_repo` (default `r0tifer/weatherBox`): the GitHub repository to take releases from.

The repository must be public for stations to see its releases. For a private one, put a
read-only fine-grained token (Contents: read, this repository only) in
`/etc/epaper_clock/github-token` (`sudo install -m 600 /dev/stdin /etc/epaper_clock/github-token`,
paste it, then Ctrl+D).

To try a release on one station first, tick **Test release** when you run the workflow. That
publishes a pre-release: stations ignore it. Install it on your test station with
`... | sudo bash -s -- --version v1.2.0`. When it works, edit the release and untick
**Set as a pre-release**; every station then takes it the next night.

| Command (in `/opt/epaper_clock`) | What it does |
|---------|--------------|
| `python3 -m epaper_station.updater status` | installed version and the last update result |
| `python3 -m epaper_station.updater check` | whether a newer release exists |
| `sudo python3 -m epaper_station.updater run --force` | update now, even if updates are off or this version failed before |
| `sudo python3 -m epaper_station.updater rollback` | go back to the previous installed version |
| `journalctl -u epaper-update` | what the nightly runs did |

A station installed straight from a git checkout reports version `dev` and takes the first
release it sees.

## Remote help (Tailscale)

[Tailscale](https://tailscale.com/) lets you log in to a station from your own computer,
wherever it is, without changing the owner's router. Ask the owner first: it gives you a way
into a computer on their home network.

1. Make a free Tailscale account and install Tailscale on your computer.
2. Install the station with `... | sudo bash -s -- --tailscale` (see [Install](#install)). It
   prints a login link; open it and approve the station. To skip the link, make an auth key in
   the Tailscale admin console (Settings → Keys) and run
   `... | sudo TS_AUTHKEY=tskey-... bash -s -- --tailscale`.
3. In the admin console, open the station's **⋯** menu and choose **Disable key expiry**.
   Otherwise it drops off your network after 180 days and needs a login on site.
4. Give each station its own name before installing (`sudo hostnamectl set-hostname
   weatherbox-grandma`); Tailscale uses it.

Tailscale SSH is turned on, so `ssh root@weatherbox-grandma` works from your computer (your
tailnet's access rules must allow SSH as root; the default rules ask you to confirm in the
browser). The station's web page is at `http://weatherbox-grandma/` too.

To push an update to every station now instead of waiting for the night, run from your
computer:

```sh
tools/update-all.sh                    # every online station whose name starts with weatherbox
tools/update-all.sh weatherbox-grandma # just one
```

## Data sources

- Weather: [Open-Meteo](https://open-meteo.com/) (CC BY 4.0)
- Place data: [GeoNames](https://www.geonames.org/) via Open-Meteo
- Approximate location before a town is chosen: [ipapi.co](https://ipapi.co/), or
  [ipwho.is](https://ipwho.is/) if that fails. They see the station's public IP address.

This setup uses the free API for personal, non-commercial use. Before selling a station or
using it commercially, review the [Open-Meteo terms](https://open-meteo.com/en/terms) and
arrange an appropriate service plan; the free API configuration is not intended for
commercial use.

## Troubleshooting

| Command | What it shows / does |
|---------|----------------------|
| `sudo station/health-report.sh` | a read-only health report for the last 7 days (power and heat, reboots, missed redraws, errors, WiFi drops, sensors, SD card); saved to `/tmp/weatherbox-health.txt` |
| `sudo systemctl status epaper-station` | service state |
| `sudo journalctl -u epaper-station -f` | network monitor, sensor and web app log |
| `sudo journalctl -t epaper-render` | the once-a-minute screen redraw's log (weather and display errors) |
| `journalctl -k -b -1` | kernel log from before the last reboot, after a crash or hang |
| `cd /opt/epaper_clock && sudo python3 -m epaper_station.render` | redraw the screen now |
| `sudo i2cdetect -y 1` | sensors on the I²C bus: `62` is the SCD41, `77` (or `76`) the BMP280 |
| `sudo systemctl stop epaper-station && cd /opt/epaper_clock && sudo python3 -m epaper_station.sensors` | one reading straight from the sensors (start the service again afterwards) |

The installer also keeps the station steady when nobody is watching it:

- The system log is kept across reboots but capped at 32 MB, so it can't fill the SD card.
- WiFi power saving is off. With it on, the Pi's radio can stop answering the web page and
  SSH while its own outgoing traffic still works.
- The Pi's hardware watchdog is on: if the system hangs for 15 seconds, it reboots itself.
- Settings and saved WiFi networks are flushed to the SD card as they are saved, so a power
  cut straight afterwards can't leave an empty file.

If the screen stays blank, check that SPI is on (`ls /dev/spidev0.0`) and that the panel's
ribbon is fully seated in the driver board. After a failed update the render log says "The
e-paper panel stayed busy" and the next update is a full refresh.

## Project layout

```text
station/                   everything that goes on the Pi (and nothing else)
  get.sh                   one-line installer: downloads a release and runs install.sh
  install.sh               installs or updates the station (see Install)
  health-report.sh         read-only health report to paste when asking for help
  config.example.json      settings format; the real config.json is created on install
  personal.example.json    dated personal messages for the message box
  epaper_station/          the Python package, run as python3 -m epaper_station.<module>
    render.py              draws the screen as an 800x480 image (cron, every minute)
    display.py             chooses a partial, full or no refresh and drives the panel
    epd7in5_v2.py          Waveshare 7.5" V2 driver (SPI)
    icons.py               weather icons drawn with Pillow
    sensors.py             BMP280 and SCD41 drivers (I2C)
    extras.py              forecast, word/quote of the day and personal messages
    manager.py             service entry point: network monitor, sensors, button and web app
    buttons.py             button gestures (short press, 5/10/20 s holds)
    station_actions.py     shutdown, factory reset, get ready to gift, and the button's address
    welcome.py             welcome screen shown in the box after "Get ready to gift"
    network_monitor.py     decides when to run the WiFi hotspot
    netctl.py              NetworkManager (nmcli) and system commands
    webapp.py              management web app; templates/ and static/ hold its pages
    settings.py            config.json handling
    runtime_state.py       state shared between the service and render.py
    weather.py             Open-Meteo current weather and daily forecasts
    trends.py              readings history and rising / steady / falling trends
    geocode.py             town search and legacy location resolution
    updater.py             nightly updates from GitHub releases, with rollback
    data/daily.json        words and quotes of the day
  deploy/                  systemd units (service, update timer), cron job, captive-portal DNS,
                           log cap, WiFi power-save and watchdog settings
  tests/                   unit tests; fakes stand in for the display and sensors
  requirements-dev.txt     packages the tests need on a development machine
enclosure/                 picture-frame wall case: OpenSCAD source, STL/3MF files, renders
docs/roadmap.md            the plan: phases, checklists and ideas for later
tools/update-all.sh        run on your computer: update every station now over Tailscale
tools/build-release.sh     builds a release's files into dist/ (the Release workflow runs it)
.github/workflows/         tests on pushes to main and on PRs; Release runs only when you start it
```

## Development

Run the tests on any machine with Python 3 (no Pi hardware needed):

```sh
cd station
python3 -m pip install -r requirements-dev.txt   # Flask and Pillow
python3 -m unittest discover -s tests -t .
```

## Tested on hardware

The gift station (a Pi 4 in the picture-frame case) and an earlier Pi 3B bench build have been
through these checks on real hardware. Phase 0 and Phase 2 in [roadmap.md](roadmap.md) list
the full plan.

- [x] Install on a fresh Pi: the screen draws, and both sensors are found (`62` SCD41, `77` BMP280).
- [x] A week running in the closed case: the clock redraws every minute without flashing, no
      crashes or reboots, no undervoltage or throttling, CPU at 56 to 58 °C.
- [x] With no saved WiFi it starts the hotspot; joining the home network from a phone through the
      setup page works.
- [x] Router off: the hotspot starts after 5 minutes, and the station rejoins the home WiFi by
      itself when the network comes back. It also comes back on its own after the power is pulled.
- [x] Every button hold: address, WiFi setup, shutdown and factory reset with its confirm press.
- [x] Automatic updates: a development build updated itself to v1.0.0, and v1.0.0 to v1.0.1.
- [x] Remote help over Tailscale, including Tailscale SSH.

Still to confirm on hardware:

- [ ] The nightly update timer installing a release unattended between 3 and 5 AM.
- [ ] A wrong WiFi password in the setup page: the hotspot comes back and the page says what went wrong.
- [ ] Internet down: the screen keeps the last weather with "Weather as of".
- [ ] Indoor temperature and humidity in the closed case against a reference thermometer and hygrometer.
- [ ] Running the install command again keeps the settings and makes no boot changes.
