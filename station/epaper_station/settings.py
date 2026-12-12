# -*- coding:utf-8 -*-

# Station settings stored in config.json in the project folder (/opt/epaper_clock on the Pi). The file holds secrets
# (hotspot password, admin password hash) so it is always written with mode 600.

import contextlib
import fcntl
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
    'place_name': '',
    'latitude': None,
    'longitude': None,
    'location_migration': '',
    'units': 'imperial',
    'timezone': '',
    'wifi_country': 'US',
    'hotspot_ssid': '',
    'hotspot_psk': '',
    'admin_password_hash': '',
    'secret_key': '',
    'button_gpio': 27,
    'partial_refresh': True,       # redraw the clock without flashing (see display.py)
    'full_refresh_minutes': 60,    # a full refresh clears ghosting this often
    'rotate_180': False,           # for a case that mounts the panel with its ribbon at the top
    'auto_update': True,           # install new GitHub releases at night (see updater.py)
    'update_repo': 'r0tifer/weatherBox',  # owner/name of the GitHub repository with the releases
}

# GPIO pins (BCM) used by the 7.5" display HAT and the I2C sensors; the button can't use them
RESERVED_GPIO = (2, 3, 8, 10, 11, 17, 18, 24, 25)
OLD_BUTTON_GPIO = 17  # the button's pin before the 7.5" display, whose RST now uses it

_lock = threading.Lock()


def _wlan_suffix():
    try:
        with open(WLAN_ADDRESS_FILE, 'r') as in_file:
            return in_file.read().strip().replace(':', '')[-4:].upper()
    except OSError:
        return secrets.token_hex(2).upper()


def _fsync_dir(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(data):
    # Write to a temp file in the same directory, then rename, so readers never see half a file
    directory = os.path.dirname(CONFIG_FILE)
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix='.config-', suffix='.json')
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as out_file:
            json.dump(data, out_file, indent=2, sort_keys=True)
            out_file.flush()
            os.fsync(out_file.fileno())
        os.replace(tmp_path, CONFIG_FILE)
        _fsync_dir(directory)  # so a power cut can't undo the rename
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

    for key in ('latitude', 'longitude'):
        if data[key] == '':
            data[key] = None
            changed = True

    # Migrate the zip/city that the old geo_ip.py script wrote to its own file
    if not data.get('city') and not data.get('zip') and data['latitude'] is None and \
            os.path.exists(LEGACY_GEO_FILE):
        try:
            with open(LEGACY_GEO_FILE, 'r') as in_file:
                geo = json.load(in_file)
            data['zip'] = str(geo.get('zip', ''))
            data['city'] = geo.get('city', '')
            changed = True
        except (OSError, ValueError):
            pass

    if 'owm_api_key' in data:
        del data['owm_api_key']
        changed = True
    # GPIO 17 is the display's RST since the 7.5" display; the button moved to GPIO 27
    if data['button_gpio'] == OLD_BUTTON_GPIO:
        data['button_gpio'] = DEFAULTS['button_gpio']
        changed = True

    if data['latitude'] is None and data.get('city') and not data['location_migration']:
        data['location_migration'] = 'pending'
        changed = True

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
    with transaction():
        return _load_unlocked()


def save(**updates):
    unknown = set(updates) - set(DEFAULTS)
    if unknown:
        raise KeyError('Unknown settings: ' + ', '.join(sorted(unknown)))
    with transaction():
        data = _load_unlocked()
        data.update(updates)
        _write(data)
        return data


# Kept by a factory reset: the hotspot name and password (printed on the card that comes with
# the station), the session key, and settings that belong to the hardware and case
FACTORY_RESET_KEEPS = ('hotspot_ssid', 'hotspot_psk', 'secret_key', 'button_gpio',
                       'partial_refresh', 'full_refresh_minutes', 'rotate_180')


def factory_reset():
    # Forget the town, units, admin password and everything else the owner chose
    with transaction():
        data = _load_unlocked()
        _write({key: data[key] for key in FACTORY_RESET_KEEPS})
        return _load_unlocked()


@contextlib.contextmanager
def transaction():
    # All config read/modify/write operations share a lock across service and cron.
    with _lock:
        with open(CONFIG_FILE + '.lock', 'a') as lock:
            os.chmod(CONFIG_FILE + '.lock', 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield


def apply_location(place, net, updates=None, expected=None):
    from . import geocode
    geocode.validate(place)
    with transaction():
        cfg = _load_unlocked()
        if expected is not None and location_identity(cfg) != location_identity(expected):
            return cfg
        updates = dict(updates or {})
        if set(updates) - set(DEFAULTS):
            raise KeyError('Unknown settings')
        net.set_timezone(place['timezone'])
        cfg.update(updates)
        cfg.update(place_name=place['label'], latitude=place['lat'], longitude=place['lon'],
                   timezone=place['timezone'], location_migration='')
        cfg.pop('city', None)
        cfg.pop('zip', None)
        _write(cfg)
        return cfg


def location_identity(cfg):
    return tuple(cfg.get(k) for k in ('place_name', 'latitude', 'longitude',
                                      'location_migration', 'city', 'zip'))


def require_location_selection(expected):
    with transaction():
        cfg = _load_unlocked()
        if location_identity(cfg) == location_identity(expected):
            cfg['location_migration'] = 'selection_required'
            _write(cfg)
        return cfg
