# -*- coding:utf-8 -*-

# Draws the time, outdoor weather and indoor readings on the 7.5" e-paper display.
# Run once per minute from cron (see deploy/epaper_clock.cron) as
#   python3 -m epaper_station.render
# The station manager also runs it
# straight away when the network state changes. While the station runs its WiFi hotspot, the
# weather section is replaced with instructions for joining it.
#
# The screen is drawn as an 800x480 black-and-white image; display.show() works out which
# part changed and sends only that, so the clock ticks without the screen flashing.

import datetime
import fcntl
import json
import os
import time
import logging

from PIL import Image, ImageDraw, ImageFont

from . import display, geocode, netctl, runtime_state, sensors, settings
from . import weather as weather_source

CACHE_DIR = '/var/lib/epaper_clock'
ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')

SCREEN_WIDTH = 800
SCREEN_HEIGHT = 480
MARGIN = 12

# Layout: the header (day, time, date) across the top, the weather below it, then the indoor
# readings (lower left) and status messages (lower right)
HEADER_BOTTOM = 74
WEATHER_BOTTOM = 296
DIVIDER_X = 400
MESSAGE_X = DIVIDER_X + MARGIN
MESSAGE_Y = WEATHER_BOTTOM + MARGIN
MESSAGE_WIDTH = SCREEN_WIDTH - MARGIN - MESSAGE_X
MESSAGE_SIZE = 26
WEATHER_TEXT_WIDTH = 560  # left of the icon

# Weather Icons glyphs for each weather.CONDITIONS icon code: (day, night)
ICONS = {'01': ('', ''),   # clear
         '02': ('', ''),   # mainly clear
         '03': ('', ''),   # partly cloudy
         '04': ('', ''),   # overcast
         '09': ('', ''),   # showers
         '10': ('', ''),   # rain
         '11': ('', ''),   # thunderstorm
         '13': ('', ''),   # snow
         '50': ('', '')}   # fog
ICON_SIZE = 150

# Each compass point covers 45 degrees, centred on its heading (N = 337.5 to 22.5)
COMPASS_POINTS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']

UNITS = {'imperial': {'temp': 'F', 'speed': 'MPH'}, 'metric': {'temp': 'C', 'speed': 'm/s'}}

_fonts = {}


def font(size, bold=False, name=None):
    name = name or ('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf')
    key = (name, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(os.path.join(ASSETS_DIR, name), size)
    return _fonts[key]


def now():
    return datetime.datetime.now()


class Canvas(object):
    # A screen image, plus a record of every string drawn and its box (used by the tests)
    def __init__(self):
        self.image = Image.new('1', (SCREEN_WIDTH, SCREEN_HEIGHT), 1)
        self.draw = ImageDraw.Draw(self.image)
        self.texts = []

    def width(self, text, size, bold=False):
        return self.draw.textlength(text, font=font(size, bold))

    def text(self, x, y, text, size, bold=False, record=None, fnt=None):
        fnt = fnt or font(size, bold)
        self.draw.text((x, y), text, font=fnt, fill=0)
        self.texts.append((record or text, self.draw.textbbox((x, y), text, font=fnt)))

    def fit(self, text, size, width, bold=False):
        # Shortens text with an ellipsis until it fits in width
        if self.width(text, size, bold) <= width:
            return text
        while text and self.width(text + '…', size, bold) > width:
            text = text[:-1]
        return text.rstrip() + '…'

    def wrap(self, text, size, width):
        # Splits text into lines that fit in width, breaking at spaces where possible
        lines, line = [], ''
        for word in text.split():
            candidate = (line + ' ' + word) if line else word
            if self.width(candidate, size) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while self.width(word, size) > width:  # a single word longer than the line
                cut = len(word)
                while cut > 1 and self.width(word[:cut], size) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        if line:
            lines.append(line)
        return lines

    def line(self, x0, y0, x1, y1, width=2):
        self.draw.line((x0, y0, x1, y1), fill=0, width=width)


def cache_file():
    return os.path.join(CACHE_DIR, 'last_weather.json')


def wind_direction(degrees):
    return COMPASS_POINTS[int(((degrees % 360) + 22.5) // 45) % 8]


def fetch_weather(cfg):
    if cfg['latitude'] is None or cfg['longitude'] is None:
        raise ValueError('Choose your town in Settings.')
    return weather_source.fetch_current_and_daily(cfg['latitude'], cfg['longitude'], cfg['units'])


def save_cache(weather, cfg):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(cache_file(), 'w') as out_file:
        json.dump({'fetched': time.time(), 'weather': weather,
                   'location': [cfg['latitude'], cfg['longitude']]}, out_file)


def load_cache(cfg):
    try:
        with open(cache_file(), 'r') as in_file:
            cached = json.load(in_file)
        if not isinstance(cached, dict) or not isinstance(cached.get('weather'), dict):
            return None, None
        if not all(key in cached['weather'] for key in
                   ('temp', 'humidity', 'description', 'icon', 'wind_speed', 'wind_deg', 'units')):
            return None, None
        location = cached.get('location')
        legacy = location is None and cfg['latitude'] is None and bool(cfg.get('city'))
        if (legacy or location == [cfg['latitude'], cfg['longitude']]) and \
                cached['weather']['units'] == cfg['units']:
            return cached['weather'], cached['fetched']
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, None


def get_weather(cfg, online):
    error = ''
    old_cfg = dict(cfg)
    migrated = False
    if online:
        try:
            if cfg['location_migration'] == 'pending':
                place = geocode.resolve_legacy(cfg['city'], cfg.get('zip', ''))
                if place:
                    cfg.update(settings.apply_location(place, netctl, expected=cfg))
                    migrated = (cfg['latitude'], cfg['longitude']) == (place['lat'], place['lon'])
                else:
                    cfg.update(settings.require_location_selection(cfg))
            weather = fetch_weather(cfg)
            # A cache write failure must not discard successfully fetched weather.
            try:
                save_cache(weather, cfg)
            except OSError:
                logging.exception('Could not save weather cache')
            return weather, None, ''
        except (OSError, ValueError, netctl.NetError):
            logging.exception('Weather refresh failed')
            error = ('Choose your town in Settings.' if cfg['latitude'] is None
                     else 'Weather is unavailable. Try again later.')
    weather, fetched = load_cache(cfg)
    # On the migration render only, retain the old cache if the new provider is down.
    if weather is None and migrated and cfg['units'] == old_cfg['units']:
        weather, fetched = load_cache(old_cfg)
        if weather is not None:
            try:
                # Preserve its age while associating the old readings with the resolved place.
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(cache_file(), 'w') as out_file:
                    json.dump({'weather': weather, 'fetched': fetched,
                               'location': [cfg['latitude'], cfg['longitude']]}, out_file)
            except OSError:
                logging.exception('Could not migrate weather cache')
    if cfg['latitude'] is None:
        error = 'Choose your town in Settings.'
    return weather, fetched, error


def draw_frame(canvas):
    canvas.line(0, HEADER_BOTTOM, SCREEN_WIDTH, HEADER_BOTTOM)
    canvas.line(0, WEATHER_BOTTOM, SCREEN_WIDTH, WEATHER_BOTTOM)
    canvas.line(DIVIDER_X, WEATHER_BOTTOM, DIVIDER_X, SCREEN_HEIGHT)


def draw_header(canvas, time_now):
    # Only the time changes from minute to minute, so it is the only part partially refreshed
    day, clock, date = (time_now.strftime('%A'), time_now.strftime('%I:%M %p'),
                        time_now.strftime('%Y-%m-%d'))
    canvas.text(MARGIN, 22, day, 28)
    canvas.text((SCREEN_WIDTH - canvas.width(clock, 54, bold=True)) // 2, 6, clock, 54, bold=True)
    canvas.text(SCREEN_WIDTH - MARGIN - canvas.width(date, 28), 22, date, 28)


def draw_weather(canvas, city, weather):
    units = UNITS[weather['units']]
    glyphs = ICONS.get(weather['icon'][:2])
    if glyphs:
        glyph = glyphs[0 if weather['icon'].endswith('d') else 1]
        icon_font = font(ICON_SIZE, name='weathericons-regular.ttf')
        left, top, right, bottom = canvas.draw.textbbox((0, 0), glyph, font=icon_font)
        x = SCREEN_WIDTH - MARGIN - 190 + (190 - (right - left)) // 2 - left
        y = HEADER_BOTTOM + (WEATHER_BOTTOM - HEADER_BOTTOM - (bottom - top)) // 2 - top
        canvas.text(x, y, glyph, ICON_SIZE, record='ICON:' + weather['icon'], fnt=icon_font)

    y = HEADER_BOTTOM + 12
    canvas.text(MARGIN, y, canvas.fit(city.split(',')[0], 40, WEATHER_TEXT_WIDTH, bold=True),
                40, bold=True)
    canvas.text(MARGIN, y + 52, '{}°{}  {}%'.format(weather['temp'], units['temp'],
                                                    weather['humidity']), 64, bold=True)
    canvas.text(MARGIN, y + 128, canvas.fit(weather['description'], 32, WEATHER_TEXT_WIDTH), 32)
    wind = 'Wind {} {}'.format(weather['wind_speed'], units['speed'])
    if weather['wind_deg'] is not None:
        wind += ' ' + wind_direction(weather['wind_deg'])
    canvas.text(MARGIN, y + 164, wind, 32)


def draw_setup_panel(canvas, cfg):
    # Shown instead of the weather while the station runs its own WiFi hotspot
    width = SCREEN_WIDTH - 2 * MARGIN
    y = HEADER_BOTTOM + 14
    canvas.text(MARGIN, y, 'WIFI SETUP', 40, bold=True)
    for i, line in enumerate(['Join: ' + cfg['hotspot_ssid'], 'Password: ' + cfg['hotspot_psk'],
                              'Open http://' + netctl.HOTSPOT_IP]):
        canvas.text(MARGIN, y + 60 + i * 48, canvas.fit(line, 34, width), 34)


def draw_indoor(canvas, indoor):
    y = WEATHER_BOTTOM + 10
    canvas.text(MARGIN, y, 'INDOOR', 24, bold=True)
    if indoor is None:
        canvas.text(MARGIN, y + 44, 'Sensor error', 32)
        return
    reading = '{}°{}'.format(indoor['temp'], indoor['unit'])
    if indoor['humidity'] is not None:
        reading += '  {}%'.format(indoor['humidity'])
    canvas.text(MARGIN, y + 36, reading, 44, bold=True)
    y += 94
    for line in (None if indoor['co2'] is None else 'CO₂ {} ppm'.format(indoor['co2']),
                 indoor['pressure']):
        if line:
            canvas.text(MARGIN, y, line, 30)
            y += 38


def draw_messages(canvas, messages):
    line_height = MESSAGE_SIZE + 6
    y = MESSAGE_Y
    for message in messages:
        for line in canvas.wrap(message, MESSAGE_SIZE, MESSAGE_WIDTH):
            if y + line_height > SCREEN_HEIGHT:
                return
            canvas.text(MESSAGE_X, y, line, MESSAGE_SIZE)
            y += line_height
        y += 6


def render():
    cfg = settings.load()
    state = runtime_state.read()

    # No point fetching while the radio is a hotspot or switching networks
    online = state['mode'] not in ('hotspot', 'connecting', 'offline')
    weather, stale_since, error = get_weather(cfg, online)
    time.tzset()
    time_now = now()
    indoor = sensors.for_display(state['indoor'], cfg['units'], now=time_now.timestamp())

    messages = []
    if state['message']:
        messages.append(state['message'])
    if not netctl.ntp_synced():
        messages.append('Clock not synced')
    if weather and stale_since and state['mode'] != 'hotspot':
        messages.append(time.strftime('Weather as of %H:%M', time.localtime(stale_since)))
    if error and (not weather or cfg['latitude'] is None):
        messages.append(error)

    canvas = Canvas()
    draw_frame(canvas)
    draw_header(canvas, time_now)
    if state['mode'] == 'hotspot':
        draw_setup_panel(canvas, cfg)
    elif weather:
        draw_weather(canvas, cfg['place_name'] or cfg.get('city', ''), weather)
    draw_indoor(canvas, indoor)
    draw_messages(canvas, messages)

    screen_mode = 'hotspot' if state['mode'] == 'hotspot' else 'normal'
    display.show(canvas.image, screen_mode, now=time_now.timestamp(),
                 rotate_180=cfg['display_rotate_180'])

    runtime_state.update(last_render=time.time(), last_error=error)
    return canvas


def main():
    # Cron and the station manager can both start a render; only one may use the display
    with open(runtime_state.lock_file('render.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return render()


if __name__ == '__main__':
    main()
