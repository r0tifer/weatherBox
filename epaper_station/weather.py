"""Open-Meteo adapter; the display consumes a provider-independent dictionary."""
import json
import math
import urllib.parse
import urllib.request

URL = 'https://api.open-meteo.com/v1/forecast'
ICON_BITMAPS = {'01': 'CLRSKY.BMP', '02': 'FWCLDS.BMP', '03': 'SCTCLDS.BMP',
                '04': 'BRKCLD.BMP', '09': 'SHWR.BMP', '10': 'RAIN.BMP',
                '11': 'THNDR.BMP', '13': 'SNOW.BMP', '50': 'MIST.BMP'}
CONDITIONS = {0: ('01', 'Clear sky'), 1: ('02', 'Mainly clear'),
              2: ('03', 'Partly cloudy'), 3: ('04', 'Overcast')}
for codes, icon, description in [((45, 48), '50', 'Fog'),
        ((51, 53, 55), '10', 'Drizzle'), ((56, 57), '10', 'Freezing drizzle'),
        ((61, 63, 65), '10', 'Rain'), ((66, 67), '10', 'Freezing rain'),
        ((71, 73, 75, 77), '13', 'Snow'), ((85, 86), '13', 'Snow showers'),
        ((80, 81, 82), '09', 'Rain showers'), ((95, 96, 97, 99), '11', 'Thunderstorm')]:
    CONDITIONS.update({code: (icon, description) for code in codes})


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('Invalid weather reading')
    return value


def fetch_current_and_daily(lat, lon, units):
    if not -90 <= number(lat) <= 90 or not -180 <= number(lon) <= 180:
        raise ValueError('Invalid coordinates')
    if units not in ('imperial', 'metric'):
        raise ValueError('Invalid units')
    daily_fields = {'high': 'temperature_2m_max', 'low': 'temperature_2m_min',
                    'precipitation_probability': 'precipitation_probability_max',
                    'weather_code': 'weather_code', 'sunrise': 'sunrise', 'sunset': 'sunset'}
    query = urllib.parse.urlencode(dict(latitude=lat, longitude=lon, timezone='auto',
        forecast_days=7, temperature_unit='fahrenheit' if units == 'imperial' else 'celsius',
        wind_speed_unit='mph' if units == 'imperial' else 'ms',
        current='temperature_2m,relative_humidity_2m,weather_code,is_day,wind_speed_10m,wind_direction_10m',
        daily=','.join(daily_fields.values())))
    with urllib.request.urlopen(URL + '?' + query, timeout=15) as response:
        data = json.load(response)
    try:
        current = data['current']
        code = number(current['weather_code'])
        day = current['is_day']
        if day not in (0, 1):
            raise ValueError('Invalid day indicator')
        icon, description = CONDITIONS.get(code, ('', 'Unknown conditions'))
        humidity = number(current['relative_humidity_2m'])
        speed = number(current['wind_speed_10m'])
        direction = current.get('wind_direction_10m')
        if not 0 <= humidity <= 100 or speed < 0:
            raise ValueError('Invalid weather reading')
        if direction is not None and not 0 <= number(direction) <= 360:
            raise ValueError('Invalid wind direction')
        result = dict(temp=round(number(current['temperature_2m'])), humidity=round(humidity),
                      description=description, icon=icon + ('d' if day else 'n') if icon else '',
                      wind_speed=round(speed), wind_deg=direction, units=units, daily=[])
    except (KeyError, TypeError) as exc:
        raise ValueError('Unexpected weather data') from exc
    daily = data.get('daily') or {}
    if isinstance(daily, dict) and isinstance(daily.get('time'), list):
        for i, date in enumerate(daily['time'][:7]):
            entry = {'date': date}
            for key, field in daily_fields.items():
                values = daily.get(field)
                value = values[i] if isinstance(values, list) and i < len(values) else None
                if key not in ('sunrise', 'sunset'):
                    try:
                        value = number(value)
                    except ValueError:
                        value = None
                elif not isinstance(value, str):
                    value = None
                entry[key] = value
            result['daily'].append(entry)
    return result
