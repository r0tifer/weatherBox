# -*- coding:utf-8 -*-

# Draws the time, outdoor weather and indoor readings on the 7.5" e-paper display.
# Run once per minute from cron (see deploy/epaper_clock.cron) as
#   python3 -m epaper_station.render
# The station manager also runs it straight away when the network state changes. While the
# station runs its WiFi hotspot, the weather section is replaced with instructions for joining
# it. The screen is drawn here as an 800x480 Pillow image; display.py decides whether the
# panel needs a partial refresh, a full refresh or nothing.

import datetime
import fcntl
import json
import logging
import os
import time

from PIL import Image, ImageDraw, ImageFont

from . import display, extras, geocode, icons, netctl, runtime_state, settings, trends, welcome, weather as weather_source

CACHE_DIR = '/var/lib/epaper_clock'
FONT_DIR = '/usr/share/fonts/truetype/dejavu'

SCREEN_WIDTH = 800
SCREEN_HEIGHT = 480

WEATHER_REFRESH = 600     # seconds; fetch weather at most this often, use the cache in between
IP_LOCATION_REFRESH = 86400  # seconds; look up the IP location again at most once a day
IP_LOCATION_RETRY = 3600     # seconds; wait this long after a failed lookup
APPROX_MESSAGE = 'Approximate location. Choose your town in Settings.'
SENSOR_MAX_AGE = 300      # seconds; older indoor readings show "Sensor error"

BLACK = 0
WHITE = 255

# Lower right box, used for status messages
MESSAGE_BOX = (420, 334, 790, 474)

# Each compass point covers 45 degrees, centred on its heading (N = 337.5 to 22.5)
COMPASS_POINTS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']

UNITS = {'imperial': {'temp': 'F', 'speed': 'mph'}, 'metric': {'temp': 'C', 'speed': 'm/s'}}

_fonts = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _fonts:
        name = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
        try:
            _fonts[key] = ImageFont.truetype(os.path.join(FONT_DIR, name), size)
        except OSError:
            _fonts[key] = ImageFont.load_default(size)  # fonts-dejavu-core missing
    return _fonts[key]


def cache_file():
    return os.path.join(CACHE_DIR, 'last_weather.json')


def wind_direction(degrees):
    return COMPASS_POINTS[int(((degrees % 360) + 22.5) // 45) % 8]


# ---------------------------------------------------------------------------------------------
# Weather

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


def history_file():
    return os.path.join(CACHE_DIR, 'history.json')


def ip_location_file():
    return os.path.join(CACHE_DIR, 'ip_location.json')


def ip_guess(cfg, online, now=None):
    """The place guessed from the IP address (cached), or None."""
    now = time.time() if now is None else now
    try:
        with open(ip_location_file()) as in_file:
            cached = json.load(in_file)
        if not isinstance(cached, dict):
            cached = {}
    except (OSError, ValueError):
        cached = {}
    place = cached.get('place')
    if place is not None:
        try:
            geocode.validate(place)
        except (KeyError, TypeError, ValueError):
            place = None
    fetched = cached.get('fetched', 0)
    attempted = cached.get('attempted', 0)
    fresh = place is not None and 0 <= now - fetched < IP_LOCATION_REFRESH
    retry_wait = 0 <= now - attempted < IP_LOCATION_RETRY
    if online and not fresh and not retry_wait:
        found = geocode.ip_location()
        cached = {'place': found or place, 'fetched': now if found else fetched, 'attempted': now}
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(ip_location_file(), 'w') as out_file:
                json.dump(cached, out_file)
        except OSError:
            logging.exception('Could not save the IP location')
        if found and not cfg.get('timezone'):
            # Keep the clock local too. Choosing a town in Settings sets it properly.
            try:
                netctl.set_timezone(found['timezone'])
            except Exception:
                logging.exception('Could not set the time zone')
        place = found or place
    return place


def get_weather(cfg, online):
    """Returns (weather or None, time of a stale reading or None, error text).

    Until a town is chosen, the weather is for a place guessed from the IP address: cfg's
    place_name is then set to the guess (in this copy only; nothing is saved)."""
    if cfg['latitude'] is None and cfg['location_migration'] != 'pending':
        guess = ip_guess(cfg, online)
        if guess is not None:
            guessed = dict(cfg, latitude=guess['lat'], longitude=guess['lon'])
            weather, stale_since, error = _get_weather(guessed, online)
            cfg['place_name'] = guess['label']
            return weather, stale_since, error or APPROX_MESSAGE
    return _get_weather(cfg, online)


def _get_weather(cfg, online):
    error = ''
    old_cfg = dict(cfg)
    migrated = False
    if online and cfg['location_migration'] != 'pending':
        # Weather changes slowly: reuse a recent reading instead of fetching every minute
        weather, fetched = load_cache(cfg)
        if weather is not None and isinstance(fetched, (int, float)) and \
                0 <= time.time() - fetched < WEATHER_REFRESH:
            return weather, None, ''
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
        except Exception:
            # Any failure here (including odd ones like a truncated HTTP response) must still
            # leave a screen to draw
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


# ---------------------------------------------------------------------------------------------
# Indoor readings (published by the station service's sensor thread)

def indoor_reading(state, units, now=None):
    """Indoor readings in the display units, or None if there is no recent reading."""
    now = time.time() if now is None else now
    raw = state.get('sensors')
    if not isinstance(raw, dict) or not isinstance(raw.get('time'), (int, float)) or \
            not 0 <= now - raw['time'] <= SENSOR_MAX_AGE:
        return None
    temp_c, humidity, pressure, co2 = (raw.get(k) for k in ('temp_c', 'humidity', 'pressure_hpa', 'co2'))
    if temp_c is None and co2 is None:
        return None
    unit = UNITS[units]['temp']
    indoor = {'unit': unit, 'temp': None, 'humidity': None, 'co2': None, 'pressure': None}
    if temp_c is not None:
        indoor['temp'] = round(temp_c * 9 / 5 + 32 if unit == 'F' else temp_c)
    if humidity is not None:
        indoor['humidity'] = round(humidity)
    if co2 is not None:
        indoor['co2'] = int(co2)
    if pressure is not None:
        indoor['pressure'] = ('{:.2f} inHg'.format(pressure * 0.0295300) if units == 'imperial'
                              else '{} hPa'.format(round(pressure)))
    return indoor


def current_trends(state, weather, stale_since, indoor, now=None):
    """Records the current readings and returns {'pressure', 'indoor', 'outdoor'}: each 'up',
    'flat', 'down' or None (not enough history yet)."""
    raw = state.get('sensors') if indoor is not None else None
    raw = raw if isinstance(raw, dict) else {}
    outdoor_c = None
    if weather and not stale_since and isinstance(weather.get('temp'), (int, float)):
        outdoor_c = weather['temp']
        if UNITS[weather['units']]['temp'] == 'F':
            outdoor_c = (outdoor_c - 32) * 5 / 9
    samples = trends.record(history_file(), now=now, pressure_hpa=raw.get('pressure_hpa'),
                            indoor_c=raw.get('temp_c'), outdoor_c=outdoor_c)
    return {name: trends.trend(samples, key, now=now) for name, key in
            (('pressure', 'pressure_hpa'), ('indoor', 'indoor_c'), ('outdoor', 'outdoor_c'))}


# ---------------------------------------------------------------------------------------------
# Drawing

def fit(draw, text, fnt, width):
    # Shorten text with an ellipsis until it fits width pixels
    if draw.textlength(text, font=fnt) <= width:
        return text
    while text and draw.textlength(text + '…', font=fnt) > width:
        text = text[:-1]
    return text.rstrip() + '…' if text else ''


def wrap(draw, text, fnt, width):
    lines, line = [], ''
    for word in text.split():
        candidate = (line + ' ' + word).strip()
        if draw.textlength(candidate, font=fnt) <= width:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = fit(draw, word, fnt, width)
    if line:
        lines.append(line)
    return lines


def draw_frame(draw):
    draw.rectangle((0, 100, SCREEN_WIDTH, 101), fill=BLACK)
    draw.rectangle((0, 322, SCREEN_WIDTH, 323), fill=BLACK)
    draw.rectangle((404, 324, 405, SCREEN_HEIGHT), fill=BLACK)


def clock_text(time_now, units):
    if units == 'imperial':
        return time_now.strftime('%I:%M %p').lstrip('0')
    return time_now.strftime('%H:%M')


def draw_header(draw, time_now, units):
    draw.text((20, 8), clock_text(time_now, units), font=font(76, True), fill=BLACK)
    for y, text in ((14, time_now.strftime('%A')),
                    (54, '{} {}'.format(time_now.strftime('%B'), time_now.day))):
        draw.text((780, y), text, font=font(30), fill=BLACK, anchor='ra')


def draw_arrow(draw, x, y, size, direction):
    """Draws a trend arrow size pixels square with its top left corner at (x, y). Returns the
    width used (0 if direction is None)."""
    if direction not in (trends.UP, trends.FLAT, trends.DOWN):
        return 0
    head = size // 2
    shaft = max(3, size // 5)
    mid = x + size // 2
    if direction == trends.FLAT:
        mid_y = y + size // 2
        draw.rectangle((x, mid_y - shaft // 2, x + size - head, mid_y + (shaft - 1) // 2), fill=BLACK)
        draw.polygon([(x + size - head, y + size // 2 - head + 1), (x + size, mid_y),
                      (x + size - head, y + size // 2 + head - 1)], fill=BLACK)
    elif direction == trends.UP:
        draw.polygon([(x + 1, y + head), (mid, y), (x + size - 1, y + head)], fill=BLACK)
        draw.rectangle((mid - shaft // 2, y + head, mid + (shaft - 1) // 2, y + size), fill=BLACK)
    else:
        draw.rectangle((mid - shaft // 2, y, mid + (shaft - 1) // 2, y + size - head), fill=BLACK)
        draw.polygon([(x + 1, y + size - head), (mid, y + size), (x + size - 1, y + size - head)],
                     fill=BLACK)
    return size


def draw_weather(draw, place, weather, trend=None):
    units = UNITS[weather['units']]
    if weather['icon']:
        icons.draw(draw, weather['icon'], 590, 112, 196)
    draw.text((20, 112), fit(draw, place.split(',')[0], font(30, True), 550), font=font(30, True),
              fill=BLACK)
    temperature = '{}°{}'.format(weather['temp'], units['temp'])
    draw.text((20, 150), temperature, font=font(80, True), fill=BLACK)
    x = 20 + draw.textlength(temperature, font=font(80, True))
    arrow = draw_arrow(draw, int(x) + 8, 178, 36, trend)
    x += 20 + (arrow + 12 if arrow else 0)
    wind = 'Wind {} {}'.format(weather['wind_speed'], units['speed'])
    if weather['wind_deg'] is not None:
        wind += ' ' + wind_direction(weather['wind_deg'])
    draw.text((x, 166), 'Humidity {}%'.format(weather['humidity']), font=font(28), fill=BLACK)
    draw.text((x, 206), fit(draw, wind, font(28), 570 - x), font=font(28), fill=BLACK)
    draw.text((20, 262), fit(draw, weather['description'], font(36), 560), font=font(36),
              fill=BLACK)


def draw_place_only(draw, place):
    draw.text((20, 112), fit(draw, (place or 'Weather station').split(',')[0], font(30, True), 760),
              font=font(30, True), fill=BLACK)
    draw.text((20, 170), 'No weather yet', font=font(40), fill=BLACK)


def draw_setup_panel(draw, cfg):
    # Shown instead of the weather while the station runs its own WiFi hotspot
    draw.text((20, 108), 'WiFi setup', font=font(36, True), fill=BLACK)
    # Until an admin password is chosen, the setup page takes the hotspot password
    login = ('4. Log in with your admin password' if cfg.get('admin_password_hash')
             else '4. Log in with the same password')
    for i, line in enumerate(('1. Join WiFi: ' + cfg['hotspot_ssid'],
                              '2. Password: ' + cfg['hotspot_psk'],
                              '3. Open http://' + netctl.HOTSPOT_IP,
                              login)):
        draw.text((20, 154 + 41 * i), fit(draw, line, font(32), 760), font=font(32), fill=BLACK)


def draw_indoor(draw, indoor, trend=None):
    trend = trend or {}
    draw.text((20, 332), 'Indoor', font=font(26, True), fill=BLACK)
    if indoor is None:
        draw.text((20, 372), 'Sensor error', font=font(40), fill=BLACK)
        return
    if indoor['pressure'] is not None:
        # The barometer, with its 3 hour tendency, on the right of the heading
        right = 390
        arrow = draw_arrow(draw, right - 20, 336, 20, trend.get('pressure'))
        right -= arrow + 6 if arrow else 0
        draw.text((right, 332), indoor['pressure'], font=font(26), fill=BLACK, anchor='ra')
    x = 20
    if indoor['temp'] is not None:
        temperature = '{}°{}'.format(indoor['temp'], indoor['unit'])
        draw.text((x, 366), temperature, font=font(50, True), fill=BLACK)
        x += draw.textlength(temperature, font=font(50, True))
        arrow = draw_arrow(draw, int(x) + 6, 380, 26, trend.get('indoor'))
        x += arrow + 6 if arrow else 0
    if indoor['humidity'] is not None:
        if x > 20:
            x += draw.textlength('  ', font=font(50, True))
        draw.text((x, 366), '{}%'.format(indoor['humidity']),
                  font=font(50, True), fill=BLACK)
    elif x == 20:
        draw.text((x, 366), '—', font=font(50, True), fill=BLACK)
    if indoor['co2'] is not None:
        draw.text((20, 432), 'CO₂ {} ppm'.format(indoor['co2']), font=font(26), fill=BLACK)


def draw_messages(draw, messages):
    x0, y, x1, bottom = MESSAGE_BOX
    fnt = font(26)
    for message in messages:
        for line in wrap(draw, message, fnt, x1 - x0):
            if y + 30 > bottom:
                return
            draw.text((x0, y), line, font=fnt, fill=BLACK)
            y += 32
        y += 6


def extra_blocks(kind, lines):
    # (text, bold, right-aligned) for each paragraph of the extra shown in the message box
    if kind == 'forecast':
        return [(lines[0], True, False)] + [(line, False, False) for line in lines[1:]]
    if kind == 'word':
        return [('Word of the day', False, False), (lines[0], True, False), (lines[1], False, False)]
    if kind == 'quote':
        return [(lines[0], False, False), (lines[1], False, True)]
    return [(line, False, False) for line in lines]


def layout_extra(draw, blocks, width, height, sizes=(26, 24, 22, 20)):
    # The largest font size at which every paragraph fits the box; returns (size, lines)
    for size in sizes:
        out = []
        for text, bold, right in blocks:
            out += [(line, bold, right) for line in wrap(draw, text, font(size, bold), width)]
        if len(out) * (size + 6) <= height:
            return size, out
    return size, out[:height // (size + 6)]


def draw_extra(draw, kind, lines):
    x0, y, x1, bottom = MESSAGE_BOX
    size, out = layout_extra(draw, extra_blocks(kind, lines), x1 - x0, bottom - y)
    for text, bold, right in out:
        if right:
            draw.text((x1, y), text, font=font(size, bold), fill=BLACK, anchor='ra')
        else:
            draw.text((x0, y), text, font=font(size, bold), fill=BLACK)
        y += size + 6


def build_frame(cfg, state, weather, indoor, messages, time_now, trend=None):
    trend = trend or {}
    image = Image.new('1', (SCREEN_WIDTH, SCREEN_HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw_frame(draw)
    draw_header(draw, time_now, cfg['units'])
    if state['mode'] == 'hotspot':
        draw_setup_panel(draw, cfg)
    elif weather:
        draw_weather(draw, cfg['place_name'] or cfg.get('city', ''), weather, trend.get('outdoor'))
    else:
        draw_place_only(draw, cfg['place_name'] or cfg.get('city', ''))
    draw_indoor(draw, indoor, trend)
    if messages:
        draw_messages(draw, messages)
    elif state['mode'] != 'hotspot':
        # Nothing to report: the forecast, a word or quote of the day, or a personal message
        try:
            extra = extras.choose(weather, time_now)
        except Exception:
            logging.exception('Could not choose the message box extra')
            extra = None
        if extra:
            draw_extra(draw, *extra)
    return image


NOTICES = {
    'shutdown': ('Safe to unplug', ['The station is shutting down. Wait 20 seconds, then unplug '
                                    'it.',
                                    'Plug it back in to start it again.']),
    'reset': ('Factory reset', ['Erasing the WiFi networks and settings.',
                                'The station restarts, then shows how to join its WiFi setup '
                                'hotspot.']),
}


def build_notice(kind, state=None):
    # Full screen notice for shutting down, a factory reset or a station packed as a gift;
    # e-paper keeps it with no power
    if kind == 'welcome':
        return welcome.build(SCREEN_WIDTH, SCREEN_HEIGHT, font, fit,
                             (state or {}).get('gift_note', ''))
    title, paragraphs = NOTICES[kind]
    image = Image.new('1', (SCREEN_WIDTH, SCREEN_HEIGHT), WHITE)
    draw = ImageDraw.Draw(image)
    draw.text((40, 60), title, font=font(64, True), fill=BLACK)
    y = 170
    for paragraph in paragraphs:
        for line in wrap(draw, paragraph, font(32), SCREEN_WIDTH - 80):
            draw.text((40, y), line, font=font(32), fill=BLACK)
            y += 42
        y += 20
    return image


def show(image, screen_mode, cfg):
    if cfg.get('rotate_180'):
        image = image.rotate(180)
        screen_mode += '-rotated'  # turning rotation on or off forces a full refresh
    display.show(image, screen_mode, cfg)
    return image


def render():
    cfg = settings.load()
    state = runtime_state.read()
    if state['notice'] in NOTICES or state['notice'] == 'welcome':
        image = build_notice(state['notice'], state)
        try:
            show(image, 'notice-' + state['notice'], cfg)
        except Exception:
            logging.exception('Screen update failed')
        return image

    # No point fetching while the radio is a hotspot or switching networks
    online = state['mode'] not in ('hotspot', 'connecting', 'offline')
    weather, stale_since, error = get_weather(cfg, online)
    time.tzset()
    time_now = datetime.datetime.now()
    indoor = indoor_reading(state, cfg['units'])
    try:
        trend = current_trends(state, weather if state['mode'] != 'hotspot' else None,
                               stale_since, indoor)
    except Exception:
        logging.exception('Could not work out the trends')
        trend = {}

    messages = []
    if state['message']:
        messages.append(state['message'])
    if not netctl.ntp_synced():
        messages.append('Clock not synced')
    if weather and stale_since and state['mode'] != 'hotspot':
        messages.append(time.strftime('Weather as of %H:%M', time.localtime(stale_since)))
    if error and (not weather or cfg['latitude'] is None):
        messages.append(error)

    image = build_frame(cfg, state, weather, indoor, messages, time_now, trend)
    screen_mode = 'hotspot' if state['mode'] == 'hotspot' else 'normal'
    try:
        image = show(image, screen_mode, cfg)
    except Exception:
        logging.exception('Screen update failed')
        error = error or 'Screen update failed. Check the display cable.'
    runtime_state.update(last_render=time.time(), last_error=error, indoor=indoor)
    return image


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s')
    # Cron and the station manager can both start a render; only one may use the display
    with open(runtime_state.lock_file('render.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        render()


if __name__ == '__main__':
    main()
