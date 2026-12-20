# -*- coding:utf-8 -*-

# Small runtime state file shared by the station manager (network monitor + web app) and the
# render script. Lives in /run so it resets on every boot.

import fcntl
import json
import os
import tempfile

STATE_DIR = '/run/epaper_clock'

DEFAULTS = {
    'mode': 'starting',    # starting | online | offline | hotspot | connecting
    'forced': False,       # hotspot was started by the button or the web app
    'message': '',         # status line shown on the e-paper screen
    'ip': '',
    'ssid': '',
    'scan_results': [],
    'last_render': None,
    'last_error': '',
    'indoor': None,        # {'temp', 'humidity', 'co2', 'pressure', 'unit'} shown by the last render
    'sensors': None,       # {'temp_c', 'humidity', 'pressure_hpa', 'co2', 'time'} from the service
    'sensors_found': None,  # names of the indoor sensors the service found, e.g. ['BMP280', 'SCD41']
    'notice': '',          # shutdown | reset | welcome: draw a full-screen notice instead of the weather
    'gift_note': '',       # one line for the welcome screen, from "Get ready to gift"
    'last_connect': None,  # {'ssid', 'ok', 'reason': join|save|error, 'time'} from the last attempt
}


def state_file():
    return os.path.join(STATE_DIR, 'state.json')


def lock_file(name):
    os.makedirs(STATE_DIR, exist_ok=True)
    return os.path.join(STATE_DIR, name)


def read():
    state = dict(DEFAULTS)
    try:
        with open(state_file(), 'r') as in_file:
            state.update(json.load(in_file))
    except (OSError, ValueError):
        pass
    return state


def update(**fields):
    # The render script and the station manager both write here, so serialise read-modify-write
    with open(lock_file('state.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read()
        state.update(fields)
        fd, tmp_path = tempfile.mkstemp(dir=STATE_DIR, prefix='.state-', suffix='.json')
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as out_file:
            json.dump(state, out_file)
        os.replace(tmp_path, state_file())
        return state
