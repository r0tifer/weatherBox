<h1 align="center">weatherBox</h1>

<p align="center">
  <strong>A little framed window on the weather, made to hang on a wall and be left alone.</strong>
</p>

<p align="center">
  <img src="docs/images/hero.png" alt="weatherBox: a wooden picture frame holding an e-paper screen that shows the time, the weather in Burlington, indoor readings and today's forecast" width="720">
</p>

weatherBox is a Raspberry Pi weather station dressed up as a small picture frame. Its paper-like
e-ink screen shows the time, the weather outside, and how the air feels inside: temperature,
humidity, CO₂ and air pressure. It sets itself up from a phone, keeps itself up to date, and
gets on with its job quietly. No app, no account, no subscription, and no glowing screen
in the hallway.

It started as a Christmas present, so it is built for someone who will never open a terminal.

## What it shows

<img src="docs/images/screen-weather.png" alt="The weatherBox screen" width="400" align="right">

- **The time and date**, big enough to read from across the room. It ticks over every minute
  without the screen flashing.
- **The weather outside**: temperature, humidity, wind and a hand-drawn icon, from
  [Open-Meteo](https://open-meteo.com/).
- **The air inside**: temperature, humidity, CO₂ and barometric pressure from two small
  sensors in the case.
- **Which way things are heading.** Little arrows show whether the pressure (over 3 hours) and
  the temperatures (over the last hour) are rising, steady or falling. Rising pressure usually
  means fair weather on the way.
- **Something to read.** The corner box takes turns between today's high, low, chance of rain
  or snow and the next sunrise or sunset, a word or quote of the day, and personal messages
  on dates you choose ("Happy birthday, Grandma!").

<br clear="right">

## A gift that sets itself up

Before it is wrapped, one button on its Status page resets the station and leaves this
picture on the screen. E-ink keeps an image with no power, so it is the first thing your
recipient sees when they open the box, with your own note along the bottom.

<p align="center">
  <img src="docs/images/screen-welcome.png" alt="Welcome screen: Hello! I'm your weatherBox. Today's forecast: 100% chance of something good. Then three steps: plug me in, join my WiFi, pick your town." width="400">
  &nbsp;
  <img src="docs/images/screen-wifi-setup.png" alt="WiFi setup screen with the hotspot name, password and address" width="400">
</p>

Plugged in for the first time, it opens its own WiFi hotspot and shows how to join it (right).
Their phone pops up a setup page; they pick their home network, then search for their town.
Until they do, it guesses the town from the internet connection, so the weather is right
straight away. Moving house later? Hold the button for 5 seconds and the hotspot comes back.

## Built to be left alone

A gift lives in someone else's house, so weatherBox looks after itself.

- **Updates itself overnight** from this repository's releases, checks it still works, and
  rolls back on its own if it doesn't.
- **Finds its way back.** After a power cut or a router reboot it rejoins the home WiFi by
  itself, and falls back to the setup hotspot only if the network is really gone.
- **Recovers from a hang.** The Pi's hardware watchdog reboots it if it ever freezes, and its
  logs are capped so they can never fill the SD card.
- **Remote help, if they agree.** With [Tailscale](https://tailscale.com/) you can look in on a
  station from your own computer without touching their router.
- **One button does the rest.** A short press shows its address; holding it longer starts WiFi
  setup, shuts down safely ("Safe to unplug") or does a factory reset.

## Made to hang on a wall

<p align="center">
  <img src="enclosure/renders/exploded.png" alt="Exploded view of the 3D-printed case" width="560">
</p>

The case is 3D printed: a moulded wood-look frame, a white bevel-cut mat around the screen,
and a black shadow box behind it that holds the electronics and hangs on two screws. The
back cover is engraved with a pixel-art cloud and the giver's name. It prints on a 256 mm bed
and fits the Pi 3 or Pi 4. See the [case guide](enclosure/README.md) for files, print
settings and assembly.

## Build your own

**What you need:**

| Part | Why |
|------|-----|
| Raspberry Pi 4 (or Pi 3 Model B) and its official power supply | the brains |
| Waveshare 7.5" e-Paper HAT V2 (800×480) | the screen |
| Adafruit BMP280 | indoor temperature and pressure |
| SCD41 breakout | CO₂ and humidity |
| A momentary push button | WiFi setup, shutdown and reset |
| A microSD card with Raspberry Pi OS (Bookworm or newer) | |

**Then:**

1. Wire the screen, sensors and button to the Pi ([pinout and wiring tables](docs/guide.md#wiring)).
2. Install the station with one line:

   ```sh
   curl -fsSL https://github.com/r0tifer/weatherBox/releases/latest/download/get.sh | sudo bash
   ```

3. Reboot, join its hotspot from your phone, and pick your town.

The [build and owner's guide](docs/guide.md) covers the details: wiring, installing, the
setup hotspot, everything on the screen, settings, automatic updates, remote help and
troubleshooting.

## Under the hood

- Python on Raspberry Pi OS: Pillow draws the screen, Flask serves the setup pages, and
  NetworkManager runs the WiFi and hotspot.
- Partial refreshes keep the clock ticking without flashing; a full refresh once an hour
  clears ghosting.
- Weather and town search come from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0), with
  place data from [GeoNames](https://www.geonames.org/). No API key needed. The free Open-Meteo
  API is for personal, non-commercial use, so check
  [its terms](https://open-meteo.com/en/terms) before selling a station.
- Unit tests run on any computer, no Pi needed:
  `cd station && python3 -m unittest discover -s tests -t .`

| Folder | What's in it |
|--------|--------------|
| [`station/`](station) | everything that runs on the Pi, plus its installer and tests |
| [`enclosure/`](enclosure) | the picture-frame case: OpenSCAD source, STL and 3MF files, renders |
| [`docs/`](docs) | the [build and owner's guide](docs/guide.md) and the [roadmap](docs/roadmap.md) |
| [`tools/`](tools) | release builder, an update-every-station script and the README picture maker |

## What's next

CO₂ calibration from the button, moon phases, and more are on the [roadmap](docs/roadmap.md).
