# E-Paper Weather Clock

A Raspberry Pi 3B with a Waveshare 7.5" e-Paper (SPI) display, built into a wooden tissue box,
that shows:

- the time, ticking every minute without the screen flashing
- outdoor weather from [Open-Meteo](https://open-meteo.com/) (no account or API key)
- indoor temperature, humidity, CO₂ and air pressure from an SCD41 and a BME280 sensor

It works over Ethernet or WiFi. With no working network it starts its own WiFi hotspot with a
setup web page, so it can be moved to a new WiFi network without a keyboard or cable.

Requires Raspberry Pi OS Bookworm or newer (uses NetworkManager).

## Contents

- [Parts](#parts)
- [Wiring](#wiring)
  - [E-Ink display](#e-ink-display-waveshare-75-v2)
  - [Indoor sensors](#indoor-sensors-scd41-and-bme280)
  - [Button (optional)](#button-optional)
- [Mounting in the box](#mounting-in-the-box)
- [Install](#install)
- [First run](#first-run)
- [WiFi hotspot](#wifi-hotspot)
- [Settings and secrets](#settings-and-secrets)
- [Upgrading an existing station](#upgrading-an-existing-station)
- [Data sources](#data-sources)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Development](#development)
- [Phase 1 hardware acceptance (pending)](#phase-1-hardware-acceptance-pending)

## Parts

| Part | Notes |
|------|-------|
| Raspberry Pi 3B | 5V 2.5A micro-USB power supply; 2.4 GHz WiFi only |
| Waveshare 7.5" e-Paper HAT (V2), 800×480 black and white | used with its driver board and 20 cm cable, not stacked on the Pi |
| Sensirion SCD41 breakout (4 pins: GND, VDD, SCL, SDA) | CO₂, temperature, humidity |
| BME280 breakout | temperature, humidity, pressure |
| Momentary push button (optional) | |

Either sensor can be left out: without the BME280 the SCD41 gives temperature and humidity;
without the SCD41 there is no CO₂ reading.

## Wiring

Wire everything with the Pi powered off. Pin numbers below are the **physical pin numbers** on
the Pi's 40-pin header: pin 1 is the corner pin nearest the SD card slot, odd pins run along
the inside row and even pins along the outside (board edge) row.

Pi header, pins used (looking down at the board, SD card end at the top):

```text
               inside            outside
  E-Ink VCC  3.3V [ 1] o   o [ 2]
  Sensor SDA      [ 3] o   o [ 4]
  Sensor SCL      [ 5] o   o [ 6]
                  [ 7] o   o [ 8]
  Sensor GND  GND [ 9] o   o [10]
  E-Ink RST       [11] o   o [12]  GPIO 18   <- E-Ink PWR
  Button          [13] o   o [14]  GND       <- Button
                  [15] o   o [16]
  Sensor VIN 3.3V [17] o   o [18]  GPIO 24   <- E-Ink BUSY
  E-Ink DIN       [19] o   o [20]  GND       <- E-Ink GND
                  [21] o   o [22]  GPIO 25   <- E-Ink DC
  E-Ink CLK       [23] o   o [24]  GPIO 8    <- E-Ink CS
```

### E-Ink display (Waveshare 7.5" V2)

The panel's ribbon plugs into the Waveshare driver board. Connect the driver board to the Pi
with the supplied cable, which ends in separate wires:

| Driver board | Pi pin                  | Notes                                   |
|--------------|-------------------------|-----------------------------------------|
| VCC          | pin 1 (3.3V)            |                                         |
| GND          | pin 20 (GND)            |                                         |
| DIN          | pin 19 (GPIO 10, MOSI)  | SPI data                                |
| CLK          | pin 23 (GPIO 11, SCLK)  | SPI clock                               |
| CS           | pin 24 (GPIO 8, CE0)    |                                         |
| DC           | pin 22 (GPIO 25)        |                                         |
| RST          | pin 11 (GPIO 17)        |                                         |
| BUSY         | pin 18 (GPIO 24)        |                                         |
| PWR          | pin 12 (GPIO 18)        | only on newer driver boards; switches the panel's power |

Check these against the labels on your driver board; if they differ, go by the labels.

`install.sh` turns on SPI, and a reboot is needed before the display responds.

### Indoor sensors (SCD41 and BME280)

Both sensors share the Pi's I²C bus, so they connect to the same four pins. Join their wires
(a small terminal strip works well), or chain them with a Qwiic/STEMMA QT cable if both
boards have that socket.

| Sensor pin  | Pi pin          | Notes                                                      |
|-------------|-----------------|------------------------------------------------------------|
| VDD / VIN   | pin 17 (3.3V)   | **3.3V only**, see below                                   |
| GND         | pin 9 (GND)     |                                                            |
| SDA         | pin 3 (GPIO 2)  |                                                            |
| SCL         | pin 5 (GPIO 3)  |                                                            |

> [!WARNING]
> Power the SCD41 board from 3.3V, never 5V. It has no voltage regulator and its pull-up
> resistors connect to VDD, so at 5V it would put 5V on the Pi's SDA and SCL pins, which take
> only 3.3V.

The SCD41 answers at I²C address 0x62 and the BME280 at 0x76 or 0x77.
[Check the sensors](#troubleshooting) after wiring them.

### Button (optional)

Momentary push button between pin 13 (GPIO 27) and pin 14 (GND). Hold for 5 seconds to start
the hotspot. Change the pin with `button_gpio` in `config.json` (it takes the GPIO number,
not the pin number). Pins the display or sensors use can't be chosen; the button moves back
to GPIO 27.

## Mounting in the box

- **Display:** the panel sits behind the window in the front wall. The window matches the
  visible area, 163 × 98 mm; the panel itself is 170 × 111 mm. Mount the driver board on the
  back of the front wall next to the panel's ribbon, and don't bend the ribbon sharply at the
  panel's edge. If the panel ends up upside down, set `"display_rotate_180": true` in
  `config.json`.
- **Pi:** in the floor notch. Drill a few vent holes near it; a Pi 3B gives off about 2 W.
- **Sensors:** on a side wall behind a few small vent holes to the room, as far from the Pi
  as the box allows, because its heat raises the temperature reading. Keep tissue lint off
  the sensor openings.

## Install

Copy this folder to the Pi and run:

```sh
sudo ./install.sh            # add --reboot to reboot automatically when needed
```

The script does everything needed on a fresh Raspberry Pi OS install, and is safe to run
again to update the station. It:

- installs the packages (Flask, gpiozero, Pillow, spidev, smbus2, i2c-tools, NetworkManager
  pieces), all from Raspberry Pi OS, with nothing from pip
- turns on SPI for the display and I²C for the sensors (`dtparam=spi=on` and
  `dtparam=i2c_arm=on` in `config.txt`). The file is backed up as
  `config.txt.epaper-bak-<date>` before the first change.
- copies the station to `/opt/epaper_clock` and creates its settings
- installs the `epaper-station` service (network monitor + web page), the cron job that
  redraws the screen every minute and the captive-portal DNS setting
- checks the web page responds and, once the boot changes are active, that the sensors are
  reporting, then draws the screen
- prints the hotspot name and password; a log of the run is kept in
  `/var/log/epaper_clock_install.log`

Reboot once after the first install so SPI and I²C are turned on.

If a sensor is missing or miswired, the screen shows "Sensor error" for the indoor reading and
everything else keeps working.

## First run

1. Open `http://<hostname>.local/` on the LAN, or join the hotspot (see
   [WiFi hotspot](#wifi-hotspot)).
2. Log in with the hotspot password shown on the screen (also printed by `install.sh`), then
   choose your own admin password.
3. Join your home WiFi network (or connect Ethernet), then open **Settings**. Search for your
   town or city, pick the matching region/country, and press **Save settings**. The clock's
   time zone is set automatically. Choose °F/mph or °C/m/s and the WiFi country as needed.

Town search needs internet access from the station; the setup pages themselves work offline.
Search choices expire after 30 minutes. Search again if a choice has expired.

## WiFi hotspot

The station starts the hotspot when:

- nothing connects within 90 seconds of boot,
- the network has been down for 5 minutes, or
- the button is held for 5 seconds, or **Start hotspot** is pressed on the Status page.

The screen then shows the hotspot name (`WeatherStation-XXXX`), its password and the address
`http://10.42.0.1`. Phones usually open the setup page by themselves after joining.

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

## Settings and secrets

`/opt/epaper_clock/config.json` holds the location settings, the hotspot password and the
admin password hash. It is readable by root only and is ignored by git.
`config.example.json` shows the format. Location is stored as `place_name`, `latitude`,
`longitude` and `timezone`. OpenWeatherMap keys and the `OWM_API_KEY` environment variable
are no longer used.

**Forgot the admin password?** Delete the `admin_password_hash` line from `config.json`; the
hotspot password works again on the next login.

## Upgrading an existing station

Run `install.sh` again. Existing passwords, units and other settings are retained.

A station built with the 4.3" UART display and the DHT22 needs the new parts and wiring above.
The button moves from GPIO 17 (pin 11) to GPIO 27 (pin 13), because the new display uses GPIO
17; `config.json` is updated by itself, but the button wire has to be moved. The UART lines an
earlier install added to `config.txt` (`enable_uart=1`, `dtoverlay=disable-bt`) are harmless
and left in place. The old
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
- Fonts: [DejaVu](https://dejavu-fonts.github.io/) and
  [Weather Icons](https://github.com/erikflowers/weather-icons) (SIL OFL 1.1), bundled in
  `epaper_station/assets/` with their licences

This setup uses the free API for personal, non-commercial use. Before selling a station or
using it commercially, review the [Open-Meteo terms](https://open-meteo.com/en/terms) and
arrange an appropriate service plan; the free API configuration is not intended for
commercial use.

## Troubleshooting

| Command | What it shows / does |
|---------|----------------------|
| `sudo systemctl status epaper-station` | service state |
| `sudo journalctl -u epaper-station -f` | network monitor and web app log |
| `cd /opt/epaper_clock && sudo python3 -m epaper_station.render` | redraw the screen now |
| `cd /opt/epaper_clock && sudo python3 -m epaper_station.sensors` | find the sensors, read them, and check the CO₂ sensor is a genuine SCD41 (serial number, 10 s self-test, single-shot reading) |
| `sudo i2cdetect -y 1` | I²C addresses that answer: 62 is the SCD41, 76 or 77 the BME280 |

If the screen stays blank, check the display wiring and that `/dev/spidev0.0` exists (SPI is
on after the reboot). A wiring fault makes the render log "The display did not finish within
30 s" rather than hang.

## Project layout

```text
install.sh                 deployment script (see Install)
config.example.json        settings format; the real config.json is created on install
epaper_station/            the Python package, run as python3 -m epaper_station.<module>
  render.py                draws the screen as an image (cron, every minute)
  display.py               sends it to the panel: partial update of what changed, or full
  epd7in5_v2.py            SPI driver for the Waveshare 7.5" V2 panel
  sensors.py               SCD41 and BME280 drivers; on-Pi sensor check
  manager.py               service entry point: network monitor, sensor readings, button and web app
  network_monitor.py       decides when to run the WiFi hotspot
  netctl.py                NetworkManager (nmcli) and system commands
  webapp.py                management web app; templates/ and static/ hold its pages
  settings.py              config.json handling
  runtime_state.py         state shared between the service and render.py
  weather.py               Open-Meteo current weather and daily forecasts
  geocode.py               town search and legacy location resolution
  assets/                  fonts for text and weather icons, with their licences
deploy/                    systemd unit, cron job and captive-portal DNS setting
tests/                     unit tests; fakes stand in for the panel, I²C bus and network
```

## Development

Run the tests from this folder on any machine with Python 3 (no Pi hardware needed):

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -t .
```

## Phase 2 hardware acceptance (pending)

The software for the new display and sensors is written and tested without hardware. Its
on-Pi checks, starting with the partial-refresh bench test, are listed under Phase 2 in
[TODO.md](TODO.md).

## Phase 1 hardware acceptance (pending)

Complete Phase 0 in [TODO.md](TODO.md) first. Then, on the Pi:

- [ ] Fresh setup: select Wasilla without an API key; verify live weather, units and local time.
- [ ] Select a non-US town and confirm its time zone and displayed weather.
- [ ] Upgrade an old city/ZIP installation and verify automatic migration and retained passwords.
- [ ] Try an ambiguous old location; confirm cached weather and a request to choose a town.
- [ ] Disconnect internet, refresh, and verify cached readings and "Weather as of".
- [ ] Run `install.sh` again; verify settings are preserved and no unnecessary boot changes occur.

These real-hardware checks have not been completed by the development test suite.
