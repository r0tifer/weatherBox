"""Town search and conservative migration of legacy US locations."""
import json
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .weather import number

URL = 'https://geocoding-api.open-meteo.com/v1/search'


def validate(place):
    if not -90 <= number(place['lat']) <= 90 or not -180 <= number(place['lon']) <= 180:
        raise ValueError('Invalid coordinates')
    if not isinstance(place['label'], str) or not place['label'].strip():
        raise ValueError('Missing place name')
    try:
        ZoneInfo(place['timezone'])
    except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
        raise ValueError('Invalid time zone') from exc
    return place


def search(name, country_code=None):
    name = name.strip()
    if len(name) < 2:
        return []
    params = dict(name=name, count=5, language='en', format='json')
    if country_code:
        params['countryCode'] = country_code
    with urllib.request.urlopen(URL + '?' + urllib.parse.urlencode(params), timeout=15) as response:
        data = json.load(response)
    if not isinstance(data, dict) or data.get('error'):
        raise ValueError('Place search unavailable')
    results = data.get('results', [])
    if not isinstance(results, list):
        raise ValueError('Unexpected place data')
    matches = []
    for row in results:
        try:
            country = row.get('country_code', '')
            if country_code and country != country_code:
                continue
            name = row['name']
            if not isinstance(name, str) or not name.strip():
                continue
            label = ', '.join(dict.fromkeys(x for x in (name, row.get('admin1'), country) if x))
            matches.append(validate(dict(label=label, name=name, id=row.get('id'),
                lat=row['latitude'], lon=row['longitude'], timezone=row['timezone'],
                country_code=country, postcodes=row.get('postcodes') or [])))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return matches[:5]


def resolve_legacy(city, zipcode):
    def exact(matches):
        return [m for m in matches if m['name'].strip().casefold() == city.strip().casefold()]
    matches = exact(search(city, 'US' if zipcode else None))
    if not zipcode:
        return matches[0] if len(matches) == 1 else None
    postal = [m for m in matches if zipcode in m['postcodes']]
    if len(postal) == 1:
        return postal[0]
    matches = exact(search(zipcode, 'US'))
    return matches[0] if len(matches) == 1 else None


# Rough location from the station's public IP address. Used only until someone picks a
# town in Settings, so a new station shows local weather straight away. IP location is often
# the ISP's hub city rather than the real town, so the screen labels it as approximate.
IP_SERVICES = (
    ('https://ipapi.co/json/',
     lambda d: (d['latitude'], d['longitude'], d['timezone'], d.get('city'),
                d.get('region'), d.get('country_code'))),
    ('https://ipwho.is/',
     lambda d: (d['latitude'], d['longitude'], d['timezone']['id'], d.get('city'),
                d.get('region'), d.get('country_code'))),
)


def ip_location():
    """Returns a place guessed from the public IP address, or None if no service answered."""
    for url, parse in IP_SERVICES:
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'weatherBox'})
            with urllib.request.urlopen(request, timeout=10) as response:
                data = json.load(response)
            if not isinstance(data, dict) or data.get('error') or data.get('success') is False:
                continue
            lat, lon, timezone, city, region, country = parse(data)
            label = ', '.join(dict.fromkeys(x for x in (city, region, country)
                                            if isinstance(x, str) and x))
            return validate(dict(label=label or 'Approximate location', name=city or '',
                                 lat=float(lat), lon=float(lon), timezone=timezone))
        except Exception:
            continue
    return None
