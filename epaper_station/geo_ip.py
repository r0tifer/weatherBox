# -*- coding:utf-8 -*-

# Looks up the zip code and city of this device's public IP. Run as
#   python3 -m epaper_station.geo_ip
# to save them to the station settings; the settings page also uses lookup() for its "Detect from IP" button.

import json
import sys
import urllib.request

from . import settings

GEO_URL = 'https://ipapi.co/json/'


def lookup():
    # ipapi.co rejects requests that use the default urllib User-Agent
    request = urllib.request.Request(GEO_URL, headers={'User-Agent': 'epaper-clock/1.0'})
    with urllib.request.urlopen(request, timeout=15) as response:
        geo = json.load(response)

    if geo.get('error'):
        raise ValueError('Geo IP lookup failed: ' + str(geo.get('reason')))
    return {'zip': str(geo['postal']), 'city': geo['city']}


def main():
    try:
        settings.save(**lookup())
    except (OSError, ValueError, KeyError) as e:
        sys.exit(str(e))


if __name__ == '__main__':
    main()
