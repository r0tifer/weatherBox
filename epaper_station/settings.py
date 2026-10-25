# -*- coding:utf-8 -*-

# Station settings stored in config.json in the project folder (/opt/epaper_clock on the Pi). The file holds secrets
# (API key, hotspot password, admin password hash) so it is always written with mode 600.

import json
import os
import secrets
import tempfile
import threading

# The project folder, one level above this package
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.path.join(PROJECT_DIR, 'config.json')
LEGACY_GEO_FILE = os.path.join(PROJECT_DIR, 'geo_ip.json')
WLAN_ADDRESS_FILE = '/sys/class/net/wlan0/address'

# No look-alike characters (0/o, 1/l/i) so the password is easy to copy off the e-paper screen
PSK_ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'
PSK_LENGTH = 10

DEFAULTS = {
    'owm_api_key': '',
    'zip': '',
    'city': '',
    'units': 'imperial',
    'timezone': '',
    'wifi_country': 'US',
    'hotspot_ssid': '',
    'hotspot_psk': '',
    'admin_password_hash': '',
    'secret_key': '',
    'button_gpio': 17,
}

_lock = threading.Lock()


def _wlan_suffix():
    try:
        with open(WLAN_ADDRESS_FILE, 'r') as in_file:
            return in_file.read().strip().replace(':', '')[-4:].upper()
    except OSError:
        return secrets.token_hex(2).upper()


def _write(data):
    # Write to a temp file in the same directory, then rename, so readers never see half a file
    directory = os.path.dirname(CONFIG_FILE)
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix='.config-', suffix='.json')
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as out_file:
            json.dump(data, out_file, indent=2, sort_keys=True)
        os.replace(tmp_path, CONFIG_FILE)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def _load_unlocked():
    try:
        with open(CONFIG_FILE, 'r') as in_file:
            data = json.load(in_file)
    except FileNotFoundError:
        data = {}

    changed = False
    for key, value in DEFAULTS.items():
        if key not in data:
            data[key] = value
            changed = True

    # Migrate the zip/city that the old geo_ip.py script wrote to its own file
    if not data['zip'] and os.path.exists(LEGACY_GEO_FILE):
        try:
            with open(LEGACY_GEO_FILE, 'r') as in_file:
                geo = json.load(in_file)
            data['zip'] = str(geo.get('zip', ''))
            data['city'] = geo.get('city', '')
            changed = True
        except (OSError, ValueError):
            pass

    if not data['hotspot_ssid']:
        data['hotspot_ssid'] = 'WeatherStation-' + _wlan_suffix()
        changed = True
    if not data['hotspot_psk']:
        data['hotspot_psk'] = ''.join(secrets.choice(PSK_ALPHABET) for _ in range(PSK_LENGTH))
        changed = True
    if not data['secret_key']:
        data['secret_key'] = secrets.token_hex(32)
        changed = True

    if changed:
        _write(data)
    return data


def load():
    with _lock:
        return _load_unlocked()


def save(**updates):
    unknown = set(updates) - set(DEFAULTS)
    if unknown:
        raise KeyError('Unknown settings: ' + ', '.join(sorted(unknown)))
    with _lock:
        data = _load_unlocked()
        data.update(updates)
        _write(data)
        return data
