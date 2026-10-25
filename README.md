# E-Paper Weather Clock

A Raspberry Pi 3 with a Waveshare 4.3" e-Paper (UART) display that shows:

- the time
- outdoor weather from [Open-Meteo](https://open-meteo.com/) (no account or API key)
- indoor temperature and humidity from a DHT22 sensor on GPIO 7

It works over Ethernet or WiFi. With no working network it starts its own WiFi hotspot with a
setup web page, so it can be moved to a new WiFi network without a keyboard or cable.

Requires Raspberry Pi OS Bookworm or newer (uses NetworkManager).

## Contents

- [Wiring](#wiring)
  - [E-Ink display](#e-ink-display-waveshare-43-uart)
  - [Temperature / humidity sensor](#temperature--humidity-sensor-dht22)
  - [Button (optional)](#button-optional)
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

## Wiring

Wire everything with the Pi powered off. Pin numbers below are the **physical pin numbers** on
the Pi's 40-pin header: pin 1 is the corner pin nearest the SD card slot, odd pins run along
the inside row and even pins along the outside (board edge) row.

Pi header, pins used (looking down at the board, SD card end at the top):

```text
          inside            outside
    3.3V  [ 1] o   o [ 2]  5V          <- E-Ink 6 VCC
          [ 3] o   o [ 4]
          [ 5] o   o [ 6]  GND         <- E-Ink 5 GND
          [ 7] o   o [ 8]  TXD         <- E-Ink 3 DIN
    GND   [ 9] o   o [10]  RXD         <- E-Ink 4 DOUT
  Button  [11] o   o [12]
          [13] o   o [14]
          [15] o   o [16]
  DHT +   [17] o   o [18]
          [19] o   o [20]
          [21] o   o [22]
          [23] o   o [24]
  DHT -   [25] o   o [26]  GPIO 7      <- DHT OUT
```

Pin 9 (GND) is for the optional button; see [Button](#button-optional).

### E-Ink display (Waveshare 4.3" UART)

The display connects to the Pi's serial port. Data crosses over: the display's input (DIN)
goes to the Pi's transmit pin (TXD), and the display's output (DOUT) goes to the Pi's
receive pin (RXD).

| E-Ink pin   | Wire\* | Pi pin            | Notes                    |
|-------------|--------|-------------------|--------------------------|
| 1 RST       | –      | not connected     | not used by this project |
| 2 WAKE_UP   | –      | not connected     | not used by this project |
| 3 DIN       | green  | pin 8 (TXD)       | Pi sends to display      |
| 4 DOUT      | white  | pin 10 (RXD)      | display replies to Pi    |
| 5 GND       | black  | pin 6 (GND)       |                          |
| 6 VCC       | red    | pin 2 (5V)        |                          |

\* Colours of the cable supplied with the display; go by the pin labels if yours differ.

> [!TIP]
> If the screen stays blank, swap the DIN and DOUT wires first; it is the most common mistake.

`install.sh` frees the serial port for the display (see [Install](#install)), and a reboot is
needed before the display responds.

### Temperature / humidity sensor (DHT22)

The sensor board has three pins marked **+**, **OUT** and **-**.

| Sensor pin | Pi pin          | Notes                                                     |
|------------|-----------------|-----------------------------------------------------------|
| +          | pin 17 (3.3V)   | use 3.3V, not 5V: OUT must not go above 3.3V              |
| OUT        | pin 26 (GPIO 7) | data; set by `DHT_PIN` in `epaper_station/render.py`      |
| -          | pin 25 (GND)    |                                                           |

Pins 25 and 26 sit side by side at the end of the inside and outside rows, so the OUT and -
wires go next to each other. A bare 4-pin DHT22 (no board) also needs a 10k resistor
between + and OUT; the 3-pin boards already have one.

> [!IMPORTANT]
> Leave SPI turned off: GPIO 7 is also SPI CE1 (`install.sh` warns if SPI is on).

### Button (optional)

Momentary push button between pin 11 (GPIO 17) and pin 9 (GND). Hold for 5 seconds to start
the hotspot. Change the pin with `button_gpio` in `config.json` (it takes the GPIO number,
not the pin number).

## Install

Copy this folder to the Pi and run:

```sh
sudo ./install.sh            # add --reboot to reboot automatically when needed
```

The script does everything needed on a fresh Raspberry Pi OS install, and is safe to run
again to update the station. It:

- installs the packages (Flask, gpiozero, pyserial, NetworkManager pieces, Adafruit_DHT)
- frees the serial port for the display: removes `console=serial0,115200` from
  `cmdline.txt` and adds `enable_uart=1` and `dtoverlay=disable-bt` to `config.txt`
  (Bluetooth has to be off on a Pi 3 so the display gets the full UART; WiFi still works).
  Each file is backed up as `<file>.epaper-bak-<date>` before the first change.
- disables hciuart and serial login prompts that would hold the port
- copies the station to `/opt/epaper_clock` and creates its settings
- installs the `epaper-station` service (network monitor + web page), the cron job that
  redraws the screen every minute and the captive-portal DNS setting
- checks the web page responds and, once the boot changes are active, draws the screen
- prints the hotspot name and password; a log of the run is kept in
  `/var/log/epaper_clock_install.log`

Reboot once after the first install so the serial port changes take effect.

The script warns if SPI is enabled, because GPIO 7 (the DHT22 data pin) is also SPI CE1.
The Adafruit_DHT sensor library is no longer maintained and may fail to install on newer
releases; the screen then shows "Sensor error" for the indoor reading and everything else
keeps working.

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

Run `install.sh` again. Existing passwords, units and other settings are retained. The old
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

## Project layout

```text
install.sh                 deployment script (see Install)
config.example.json        settings format; the real config.json is created on install
epaper_station/            the Python package, run as python3 -m epaper_station.<module>
  render.py                draws the e-paper screen (cron, every minute)
  manager.py               service entry point: network monitor, button and web app
  network_monitor.py       decides when to run the WiFi hotspot
  netctl.py                NetworkManager (nmcli) and system commands
  webapp.py                management web app; templates/ and static/ hold its pages
  settings.py              config.json handling
  runtime_state.py         state shared between the service and render.py
  weather.py               Open-Meteo current weather and daily forecasts
  geocode.py               town search and legacy location resolution
  waveshare_epaper.py      serial driver for the Waveshare 4.3" display
deploy/                    systemd unit, cron job and captive-portal DNS setting
tests/                     unit tests; tests/stubs fakes the display and sensor libraries
```

## Development

Run the tests from this folder on any machine with Python 3 (no Pi hardware needed):

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -t .
```

## Phase 1 hardware acceptance (pending)

Complete Phase 0 in [TODO.md](TODO.md) first. Then, on the Pi:

- [ ] Fresh setup: select Wasilla without an API key; verify live weather, units and local time.
- [ ] Select a non-US town and confirm its time zone and displayed weather.
- [ ] Upgrade an old city/ZIP installation and verify automatic migration and retained passwords.
- [ ] Try an ambiguous old location; confirm cached weather and a request to choose a town.
- [ ] Disconnect internet, refresh, and verify cached readings and "Weather as of".
- [ ] Run `install.sh` again; verify settings are preserved and no unnecessary boot changes occur.

These real-hardware checks have not been completed by the development test suite.
