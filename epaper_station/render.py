# -*- coding:utf-8 -*-

# Draws the time, outdoor weather and indoor temperature/humidity on the e-paper display.
# Run once per minute from cron (see deploy/epaper_clock.cron) as
#   python3 -m epaper_station.render
# The station manager also runs it
# straight away when the network state changes. While the station runs its WiFi hotspot, the
# weather section is replaced with instructions for joining it.

import datetime
import fcntl
import json
import os
import time
import urllib.parse
import urllib.request

try:
    import Adafruit_DHT
except ImportError:
    Adafruit_DHT = None  # library missing: show "Sensor error" instead of a blank screen

from . import netctl, runtime_state, settings
from .waveshare_epaper import (FONT_SIZE_32, FONT_SIZE_48, FONT_SIZE_64, MEM_FLASH, MEM_SD,
                               ROTATION_180, Screen)

CACHE_DIR = '/var/lib/epaper_clock'
WEATHER_URL = 'https://api.openweathermap.org/data/2.5/weather'

SCREEN_WIDTH = 800
SCREEN_HEIGHT = 600
DHT_PIN = 7

# Lower right box, used for status messages
MESSAGE_X = 410
MESSAGE_Y = 330
MESSAGE_WIDTH = 380

#############################################
# Icon numbers - file name - description
# 01  CLRSKY  clear sky
# 02  FWCLDS  few clouds
# 03  SCTCLDS scattered clouds
# 04  BRKCLD  broken clouds
# 09  SHWR    shower rain
# 10  RAIN    rain
# 11  THNDR   thunderstorm
# 13  SNOW    snow
# 50  MIST    mist
# OpenWeatherMap appends 'd' (day) or 'n' (night); both use the same bitmap.
#############################################
ICON_BITMAPS = {'01': 'CLRSKY.BMP', '02': 'FWCLDS.BMP', '03': 'SCTCLDS.BMP', '04': 'BRKCLD.BMP',
                '09': 'SHWR.BMP', '10': 'RAIN.BMP', '11': 'THNDR.BMP', '13': 'SNOW.BMP', '50': 'MIST.BMP'}

# Each compass point covers 45 degrees, centred on its heading (N = 337.5 to 22.5)
COMPASS_POINTS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']

UNITS = {'imperial': {'temp': 'F', 'speed': 'MPH'}, 'metric': {'temp': 'C', 'speed': 'm/s'}}


def cache_file():
    return os.path.join(CACHE_DIR, 'last_weather.json')


def load_api_key(cfg):
    # The OWM_API_KEY environment variable wins over the saved setting
    return os.environ.get('OWM_API_KEY') or cfg['owm_api_key']


def wind_direction(degrees):
    return COMPASS_POINTS[int(((degrees % 360) + 22.5) // 45) % 8]


def fetch_weather(cfg):
    if not cfg['zip']:
        raise ValueError('No zip code set. Open the settings page.')
    api_key = load_api_key(cfg)
    if not api_key:
        raise ValueError('No OpenWeatherMap API key. Open the settings page.')

    query = urllib.parse.urlencode({'zip': cfg['zip'] + ',us', 'units': cfg['units'],
                                    'appid': api_key})
    with urllib.request.urlopen(WEATHER_URL + '?' + query, timeout=15) as response:
        wdata = json.load(response)
    try:
        return {
            'temp': round(wdata['main']['temp']),
            'humidity': wdata['main']['humidity'],
            'description': wdata['weather'][0]['description'],
            'icon': wdata['weather'][0]['icon'],
            'wind_speed': round(wdata['wind']['speed']),
            # OpenWeatherMap leaves out the wind direction when the air is calm
            'wind_deg': wdata['wind'].get('deg'),
            'units': cfg['units'],
        }
    except (KeyError, IndexError, TypeError):
        raise ValueError('Unexpected weather data!')


def save_cache(weather):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(cache_file(), 'w') as out_file:
        json.dump({'fetched': time.time(), 'weather': weather}, out_file)


def load_cache(units):
    # Returns (weather, fetched_timestamp), or (None, None) if there is no usable cache
    try:
        with open(cache_file(), 'r') as in_file:
            cached = json.load(in_file)
        if cached['weather']['units'] == units:
            return cached['weather'], cached['fetched']
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, None


def get_weather(cfg, online):
    # Returns (weather, stale_since, error). stale_since is set when showing cached data.
    if online:
        try:
            weather = fetch_weather(cfg)
            save_cache(weather)
            return weather, None, ''
        except (OSError, ValueError) as e:
            error = 'Weather: ' + str(e)
    else:
        error = ''
    weather, fetched = load_cache(cfg['units'])
    return weather, fetched, error


def read_indoor(units):
    if Adafruit_DHT is None:
        return None
    # read_retry returns None, None if every retry fails
    humidity, temp_c = Adafruit_DHT.read_retry(Adafruit_DHT.DHT22, DHT_PIN)
    if humidity is None or temp_c is None:
        return None
    unit = UNITS[units]['temp']
    temp = temp_c * 9 / 5 + 32 if unit == 'F' else temp_c
    return {'temp': round(temp), 'humidity': round(humidity), 'unit': unit}


def draw_frame(screen):
    # Draw frames to create separate segments for information display
    line_y = 80

    # Top lines
    screen.line(0, line_y, SCREEN_WIDTH, line_y)
    screen.line(0, line_y + 1, SCREEN_WIDTH, line_y + 1)

    # Bottom lines
    screen.line(400, line_y + 235, SCREEN_WIDTH, line_y + 235)
    screen.line(400, line_y + 236, SCREEN_WIDTH, line_y + 236)

    # Vertical divider between the lower left and lower right boxes
    screen.line(400, 315, 400, SCREEN_HEIGHT - 1)

    # Divider above the indoor section
    screen.line(0, 360, 300, 360)
    screen.line(0, 370, 300, 370)


def draw_header(screen, time_now):
    # Display time, date, and day of the week top section
    clock_x = 0
    clock_y = 10

    screen.set_en_font_size(FONT_SIZE_48)
    screen.text(clock_x, clock_y, time_now.strftime('%A'))
    screen.set_en_font_size(FONT_SIZE_64)
    screen.text(clock_x + 230, clock_y, time_now.strftime('%I:%M %p'))
    screen.set_en_font_size(FONT_SIZE_48)
    screen.text(clock_x + 480, clock_y, time_now.strftime('%Y-%m-%d'))


def draw_weather(screen, city, weather):
    units = UNITS[weather['units']]

    # Draw the weather icon on the screen in middle right section
    bmp_name = ICON_BITMAPS.get(weather['icon'][:2])
    if bmp_name:
        screen.bitmap(500, 85, bmp_name)

    # Populate middle section of display
    screen.set_en_font_size(FONT_SIZE_64)
    middle_x = 0
    middle_y = 100

    screen.text(middle_x, middle_y, city)
    screen.text(middle_x, middle_y + 65,
                '{}{} {}%'.format(weather['temp'], units['temp'], weather['humidity']))
    screen.text(middle_x, middle_y + 120, weather['description'])

    # Populate lower left box with wind speed and direction
    screen.set_en_font_size(FONT_SIZE_48)
    wind_string = 'Wind {} {}'.format(weather['wind_speed'], units['speed'])
    if weather['wind_deg'] is not None:
        wind_string += ' ' + wind_direction(weather['wind_deg'])
    screen.text(0, 295, wind_string)


def draw_setup_panel(screen, cfg):
    # Shown instead of the weather while the station runs its own WiFi hotspot
    screen.set_en_font_size(FONT_SIZE_48)
    screen.text(0, 100, 'WIFI SETUP')
    screen.text(0, 150, 'Join: ' + cfg['hotspot_ssid'])
    screen.text(0, 200, 'Password: ' + cfg['hotspot_psk'])
    screen.text(0, 250, 'Open http://' + netctl.HOTSPOT_IP)


def draw_indoor(screen, indoor):
    screen.set_en_font_size(FONT_SIZE_48)
    screen.text(0, 380, 'INDOOR')
    if indoor is None:
        screen.text(0, 435, 'Sensor error')
    else:
        screen.text(0, 435, 'Temp {}{}'.format(indoor['temp'], indoor['unit']))
        screen.text(0, 485, 'Humidity {}%'.format(indoor['humidity']))


def draw_messages(screen, messages):
    screen.set_en_font_size(FONT_SIZE_32)
    y = MESSAGE_Y
    for message in messages:
        if y + 32 > SCREEN_HEIGHT:
            break
        y = screen.wrap_text(MESSAGE_X, y, MESSAGE_WIDTH, message, FONT_SIZE_32, line_space=6)


def render():
    cfg = settings.load()
    state = runtime_state.read()
    time_now = datetime.datetime.now()

    # No point fetching while the radio is a hotspot or switching networks
    online = state['mode'] not in ('hotspot', 'connecting')
    weather, stale_since, error = get_weather(cfg, online)
    indoor = read_indoor(cfg['units'])

    messages = []
    if state['message']:
        messages.append(state['message'])
    if not netctl.ntp_synced():
        messages.append('Clock not synced')
    if weather and stale_since and state['mode'] != 'hotspot':
        messages.append(time.strftime('Weather as of %H:%M', time.localtime(stale_since)))
    if error and not weather:
        messages.append(error)

    screen = Screen('/dev/ttyAMA0')
    screen.connect()
    screen.handshake()

    # Set where to retrieve images and font
    screen.set_memory(MEM_FLASH)

    # The following group of calls is only required when uploading new images or fonts
    #screen.set_memory(MEM_SD)
    #time.sleep(5)
    #screen.load_pic()
    #time.sleep(30)
    # End of group

    screen.clear()
    screen.set_rotation(ROTATION_180)

    draw_frame(screen)
    draw_header(screen, time_now)
    if state['mode'] == 'hotspot':
        draw_setup_panel(screen, cfg)
    elif weather:
        draw_weather(screen, cfg['city'], weather)
    draw_indoor(screen, indoor)
    draw_messages(screen, messages)

    screen.update()
    screen.disconnect()

    runtime_state.update(last_render=time.time(), last_error=error, indoor=indoor)


def main():
    # Cron and the station manager can both start a render; only one may use the serial port
    with open(runtime_state.lock_file('render.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        render()


if __name__ == '__main__':
    main()
