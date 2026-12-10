# -*- coding:utf-8 -*-

# What the message box shows when there is nothing to report: the day's forecast, alternating
# every few minutes with a word or quote of the day (from data/daily.json), or a personal
# message for the date from personal.json in the project folder. Everything is local, so it
# works without internet.

import datetime
import json
import logging
import os

from . import settings

DAILY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'daily.json')
ROTATE_MINUTES = 5          # forecast and word/quote take turns this often
TOMORROW_FROM_HOUR = 18     # from this hour the forecast is for tomorrow

SNOW_CODES = {71, 73, 75, 77, 85, 86}
RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}

log = logging.getLogger(__name__)


def personal_file():
    # Next to config.json in the project folder (/opt/epaper_clock on the Pi)
    return os.path.join(os.path.dirname(settings.CONFIG_FILE), 'personal.json')


def _load(path):
    try:
        with open(path, encoding='utf-8') as in_file:
            return json.load(in_file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        log.exception('Could not read %s', path)
        return None


def _clock(text, units):
    # Open-Meteo gives local times as '2026-12-07T15:42'
    try:
        moment = datetime.datetime.strptime(text, '%Y-%m-%dT%H:%M')
    except (TypeError, ValueError):
        return None
    if units == 'imperial':
        return moment, moment.strftime('%I:%M %p').lstrip('0')
    return moment, moment.strftime('%H:%M')


def forecast(weather, now):
    """Lines for today's forecast (tomorrow's in the evening), or None without daily data."""
    if not weather or not weather.get('daily'):
        return None
    days = {d.get('date'): d for d in weather['daily'] if isinstance(d, dict)}
    tomorrow = now.date() + datetime.timedelta(days=1)
    if now.hour >= TOMORROW_FROM_HOUR and tomorrow.isoformat() in days:
        title, day = 'Tomorrow', days[tomorrow.isoformat()]
    elif now.date().isoformat() in days:
        title, day = 'Today', days[now.date().isoformat()]
    else:
        return None
    if day.get('high') is None or day.get('low') is None:
        return None
    lines = [title, 'High {}°  Low {}°'.format(round(day['high']), round(day['low']))]
    chance = day.get('precipitation_probability')
    if chance:
        code = day.get('weather_code')
        kind = 'snow' if code in SNOW_CODES else 'rain' if code in RAIN_CODES else 'precipitation'
        lines.append('{}% chance of {}'.format(round(chance), kind))
    # The next sunrise or sunset, whichever comes first
    units = weather.get('units', 'imperial')
    events = []
    for entry in (days.get(now.date().isoformat()), days.get(tomorrow.isoformat())):
        for key, label in (('sunrise', 'Sunrise'), ('sunset', 'Sunset')):
            parsed = _clock((entry or {}).get(key), units)
            if parsed and parsed[0] > now:
                events.append((parsed[0], '{} {}'.format(label, parsed[1])))
    if events:
        lines.append(min(events)[1])
    return lines


def daily_item(today):
    """A personal message for today's date, else the word or quote of the day.
    Returns ('personal' | 'word' | 'quote', lines) or None."""
    personal = _load(personal_file())
    if isinstance(personal, dict):
        text = personal.get(today.strftime('%m-%d'))
        if isinstance(text, str) and text.strip():
            return 'personal', [text.strip()]
    data = _load(DAILY_FILE) or {}
    quotes = [q for q in data.get('quotes', []) if isinstance(q, list) and len(q) == 2]
    words = [w for w in data.get('words', []) if isinstance(w, list) and len(w) == 2]
    n = today.toordinal()
    # Alternate days: words on even days, quotes on odd days; each list cycles on its own
    if words and (n % 2 == 0 or not quotes):
        word, meaning = words[(n // 2) % len(words)]
        return 'word', [word, meaning]
    if quotes:
        text, author = quotes[(n // 2) % len(quotes)]
        return 'quote', ['“{}”'.format(text), '— ' + author]
    return None


def choose(weather, now):
    """What to show in the message box: ('forecast' | 'personal' | 'word' | 'quote', lines)."""
    lines = forecast(weather, now)
    item = daily_item(now.date())
    if lines and (item is None or (now.minute // ROTATE_MINUTES) % 2 == 0):
        return 'forecast', lines
    return item
