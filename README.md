# E-Paper Weather Clock

A Raspberry Pi 3 Model B with a Waveshare 7.5" e-Paper HAT (V2) that shows:

- the time
- outdoor weather from [Open-Meteo](https://open-meteo.com/) (no account or API key)
- indoor temperature, humidity, CO₂ and air pressure from a BMP280 and an SCD41 sensor

It works over Ethernet or WiFi. With no working network it starts its own WiFi hotspot with a
setup web page, so it can be moved to a new WiFi network without a keyboard or cable.

Requires Raspberry Pi OS Bookworm or newer (uses NetworkManager). The Pi 3B's WiFi is
2.4 GHz only, so the home router needs a 2.4 GHz network.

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
- [Data sources](#data-sources)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Development](#development)
- [Hardware acceptance (pending)](#hardware-acceptance-pending)

## Parts

| Part | Notes |
|------|-------|
| Raspberry Pi 3 Model B (V1.2) | 1 GB; 2.4 GHz WiFi only |
| 5V 2.5A micro-USB power supply | the official one; a weak supply causes resets and SD card damage |
| Waveshare 7.5" e-Paper HAT V2 (SKU 13504) | 800×480 black and white, SPI. Check the panel says V2 |
| Adafruit BMP280 (product 2651) | temperature and pressure; **no humidity** |
| SCD41 breakout (generic blue board) | CO₂, plus humidity; 3.3V only |
| Momentary push button (Adafruit 1490) | optional, for WiFi setup |

The Adafruit SEN6x QT adapter and its JST GH cable are not used.

## Wiring

Wire everything with the Pi powered off. Pin numbers below are the **physical pin numbers** on
the Pi's 40-pin header: pin 1 is the corner pin nearest the SD card slot, odd pins run along
the inside row and even pins along the outside (board edge) row.

Pi header, pins used (looking down at the board, SD card end at the top):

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

Change the pin with `button_gpio` in `config.json` (it takes the GPIO number,
not the pin number). GPIO 17, which older versions used, is now the display's RST pin, so a
setting of 17 is moved to 27 automatically.

## Install

Copy this folder to the Pi and run:

```sh
sudo ./install.sh            # add --reboot to reboot automatically when needed
```

The script does everything needed on a fresh Raspberry Pi OS install, and is safe to run
again to update the station. It:

- installs the packages (Flask, gpiozero, Pillow, spidev, smbus2, DejaVu fonts,
  NetworkManager pieces, i2c-tools)
- turns on SPI (display) and I²C (sensors) in `config.txt`, under `[all]`, and loads the
  `i2c-dev` module at boot. The file is backed up as `config.txt.epaper-bak-<date>` before
  the first change. Lines that an install for the old 4.3" UART display added are left alone.
- copies the station to `/opt/epaper_clock` and creates its settings
- installs the `epaper-station` service (network monitor, sensors and web page), the cron job
  that redraws the screen every minute and the captive-portal DNS setting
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
  `epaper_station/data/daily.json`. Add or change entries there; keep quotes under about 90
  characters so they fit.
- a personal message instead of the word or quote, on dates listed in `personal.json`. Copy
  `personal.example.json` to `personal.json`, write messages by date (`"12-25": "Merry
  Christmas!"`), and run `install.sh` to copy it to the station (or edit
  `/opt/epaper_clock/personal.json` directly).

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

Run `install.sh` again. Existing passwords, units and other settings are retained (a button on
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
| `sudo systemctl status epaper-station` | service state |
| `sudo journalctl -u epaper-station -f` | network monitor, sensor and web app log |
| `cd /opt/epaper_clock && sudo python3 -m epaper_station.render` | redraw the screen now |
| `sudo i2cdetect -y 1` | sensors on the I²C bus: `62` is the SCD41, `77` (or `76`) the BMP280 |
| `sudo systemctl stop epaper-station && cd /opt/epaper_clock && sudo python3 -m epaper_station.sensors` | one reading straight from the sensors (start the service again afterwards) |

If the screen stays blank, check that SPI is on (`ls /dev/spidev0.0`) and that the panel's
ribbon is fully seated in the driver board. After a failed update the render log says "The
e-paper panel stayed busy" and the next update is a full refresh.

## Project layout

```text
install.sh                 deployment script (see Install)
config.example.json        settings format; the real config.json is created on install
epaper_station/            the Python package, run as python3 -m epaper_station.<module>
  render.py                draws the screen as an 800x480 image (cron, every minute)
  display.py               chooses a partial, full or no refresh and drives the panel
  epd7in5_v2.py            Waveshare 7.5" V2 driver (SPI)
  icons.py                 weather icons drawn with Pillow
  sensors.py               BMP280 and SCD41 drivers (I2C)
  manager.py               service entry point: network monitor, sensors, button and web app
  buttons.py               button gestures (short press, 5/10/20 s holds)
  station_actions.py       shutdown, factory reset and the address shown by the button
  network_monitor.py       decides when to run the WiFi hotspot
  netctl.py                NetworkManager (nmcli) and system commands
  webapp.py                management web app; templates/ and static/ hold its pages
  settings.py              config.json handling
  runtime_state.py         state shared between the service and render.py
  weather.py               Open-Meteo current weather and daily forecasts
  trends.py                readings history and rising / steady / falling trends
  geocode.py               town search and legacy location resolution
deploy/                    systemd unit, cron job and captive-portal DNS setting
tests/                     unit tests; fakes stand in for the display and sensors
```

## Development

Run the tests from this folder on any machine with Python 3 (no Pi hardware needed):

```sh
python3 -m pip install -r requirements-dev.txt   # Flask and Pillow
python3 -m unittest discover -s tests -t .
```

## Hardware acceptance (pending)

Phase 0 and Phase 2 in [TODO.md](TODO.md) list the full checks. In short, on the Pi:

- [ ] Fresh install with `--reboot`: the screen draws, and the summary lists BMP280 and SCD41.
- [ ] For an hour the clock changes every minute without flashing, and a full refresh runs on the hour.
- [ ] Hotspot, joining WiFi, a wrong password and the router turned off all behave as in [WiFi hotspot](#wifi-hotspot).
- [ ] In the closed box after 2 hours, temperature and humidity match a reference thermometer and hygrometer.
- [ ] Disconnect internet: the screen keeps the last weather with "Weather as of".
- [ ] Run `install.sh` again: settings are kept and no boot changes are made.

These checks have not been run on real hardware yet; the unit tests use fakes.
