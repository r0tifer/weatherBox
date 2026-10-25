E-PAPER WEATHER CLOCK
Raspberry Pi 3 + Waveshare 4.3" e-Paper (UART) display showing the time, outdoor weather
from OpenWeatherMap, and indoor temperature/humidity from a DHT22 sensor on GPIO 7.
Works over Ethernet or WiFi. With no working network it starts its own WiFi hotspot with a
setup web page, so it can be moved to a new WiFi network without a keyboard or cable.

Requires Raspberry Pi OS Bookworm or newer (uses NetworkManager).

INSTALL
Copy this folder to the Pi and run:
  sudo ./install.sh            (add --reboot to reboot automatically when needed)
The script does everything needed on a fresh Raspberry Pi OS install, and is safe to run
again to update the station:
  - installs the packages (Flask, gpiozero, pyserial, NetworkManager pieces, Adafruit_DHT)
  - frees the serial port for the display: removes console=serial0,115200 from
    cmdline.txt and adds enable_uart=1 and dtoverlay=disable-bt to config.txt
    (Bluetooth has to be off on a Pi 3 so the display gets the full UART; WiFi still works).
    Each file is backed up as <file>.epaper-bak-<date> before the first change.
  - disables hciuart and serial login prompts that would hold the port
  - copies the station to /opt/epaper_clock and creates its settings
  - installs the epaper-station service (network monitor + web page), the cron job that
    redraws the screen every minute and the captive-portal DNS setting
  - checks the web page responds and, once the boot changes are active, draws the screen
  - prints the hotspot name and password; a log of the run is kept in
    /var/log/epaper_clock_install.log
Reboot once after the first install so the serial port changes take effect.

The script warns if SPI is enabled, because GPIO 7 (the DHT22 data pin) is also SPI CE1.
The Adafruit_DHT sensor library is no longer maintained and may fail to install on newer
releases; the screen then shows "Sensor error" for the indoor reading and everything else
keeps working.


FIRST RUN
1. Open http://<hostname>.local/ on the LAN, or join the hotspot (see below).
2. Log in with the hotspot password shown on the screen (also printed by install.sh), then
   choose your own admin password.
3. On the Settings page enter the OpenWeatherMap API key, zip code and city (or use "Detect
   location from IP"), units, time zone and WiFi country.


WIFI HOTSPOT
The station starts the hotspot when:
  - nothing connects within 90 seconds of boot,
  - the network has been down for 5 minutes, or
  - the button is held for 5 seconds, or "Start hotspot" is pressed on the Status page.
The screen then shows the hotspot name (WeatherStation-XXXX), its password and the address
http://10.42.0.1. Phones usually open the setup page by themselves after joining.

Pick your network, enter its password and press Connect. Your phone drops off the hotspot at
that point, because the Pi has a single WiFi radio; watch the station's screen for the result.
It shows "Connected to <network> <address>" or, if joining failed, turns the hotspot back on.
After a failure, rejoin the hotspot: the WiFi page explains what went wrong and has the same
network already selected, so you only need to fix the password.
Use "Add network manually" for hidden networks or WPA3-only networks that aren't in range yet.

While the hotspot is on, the station tries the saved networks again every 5 minutes (unless
someone is connected to the hotspot) and switches back as soon as one works or a cable is
plugged in. A hotspot started by the button or the Status page turns itself off 15 minutes
after the last page visit.


BUTTON (optional)
Momentary push button between GPIO 17 (pin 11) and GND (pin 9). Hold for 5 seconds to start
the hotspot. Change the pin with "button_gpio" in config.json.


SETTINGS AND SECRETS
/opt/epaper_clock/config.json holds the settings, the API key, the hotspot password and the
admin password hash. It is readable by root only and is ignored by git. config.example.json
shows the format. The OWM_API_KEY environment variable overrides the saved API key.

Forgot the admin password? Delete the "admin_password_hash" line from config.json; the
hotspot password works again on the next login.


TROUBLESHOOTING
  sudo systemctl status epaper-station        service state
  sudo journalctl -u epaper-station -f        network monitor and web app log
  cd /opt/epaper_clock && sudo python3 -m epaper_station.render   redraw the screen now


PROJECT LAYOUT
  install.sh                 deployment script (see INSTALL)
  config.example.json        settings format; the real config.json is created on install
  epaper_station/            the Python package, run as python3 -m epaper_station.<module>
    render.py                draws the e-paper screen (cron, every minute)
    manager.py               service entry point: network monitor, button and web app
    network_monitor.py       decides when to run the WiFi hotspot
    netctl.py                NetworkManager (nmcli) and system commands
    webapp.py                management web app; templates/ and static/ hold its pages
    settings.py              config.json handling
    runtime_state.py         state shared between the service and render.py
    geo_ip.py                zip/city lookup from the public IP
    waveshare_epaper.py      serial driver for the Waveshare 4.3" display
  deploy/                    systemd unit, cron job and captive-portal DNS setting
  tests/                     unit tests; tests/stubs fakes the display and sensor libraries


DEVELOPMENT
Run the tests from this folder on any machine with Python 3 (no Pi hardware needed):
  python3 -m pip install -r requirements-dev.txt
  python3 -m unittest discover -s tests -t .


CURRENT PINOUT
PI3 Pin  |  E-Ink Pin
5.0v     |  RED
GND      |  BLACK
RXD      |  WHITE
TXD      |  GREEN
