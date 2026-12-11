# -*- coding:utf-8 -*-

# Keeps a few hours of readings so the screen can show whether pressure and temperatures are
# rising, steady or falling. The render script records a sample every few minutes into a small
# JSON file under /var/lib, so the history survives restarts and power cuts; samples older than
# the longest trend window are dropped on every write.
#
# Pressure uses the usual barometer tendency: the change over 3 hours, steady within
# 0.02 inHg (about 0.7 hPa). A rising barometer usually means fair weather is coming, a falling
# one means unsettled weather. Temperatures use the change over the last hour.

import json
import logging
import os
import tempfile
import time

SAMPLE_EVERY = 300        # seconds between stored samples
AVERAGE = 900             # seconds of samples averaged at each end, to smooth sensor noise
KEEP = 4 * 3600           # seconds of history kept

# key: (window in seconds, least change over the window that counts as rising or falling)
TRENDS = {
    'pressure_hpa': (3 * 3600, 0.7),
    'indoor_c': (3600, 0.6),
    'outdoor_c': (3600, 1.0),
}
MIN_SPAN = 3600           # seconds of history needed before any arrow is shown

UP, FLAT, DOWN = 'up', 'flat', 'down'


def load(path):
    try:
        with open(path) as in_file:
            samples = json.load(in_file)
    except (OSError, ValueError):
        return []
    if not isinstance(samples, list):
        return []
    return [s for s in samples if isinstance(s, dict) and isinstance(s.get('time'), (int, float))]


def _save(path, samples):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix='.history-', suffix='.json')
    try:
        with os.fdopen(fd, 'w') as out_file:
            json.dump(samples, out_file)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def record(path, now=None, **values):
    """Add a sample of values (None values are skipped) if the last one is old enough.

    Returns the history, newest last."""
    now = time.time() if now is None else now
    samples = load(path)
    # A clock that jumped backwards (e.g. before NTP sync) would leave samples from the future
    samples = [s for s in samples if 0 <= now - s['time'] <= KEEP]
    values = {k: v for k, v in values.items() if isinstance(v, (int, float))}
    if values and (not samples or now - samples[-1]['time'] >= SAMPLE_EVERY):
        samples.append(dict(values, time=now))
        try:
            _save(path, samples)
        except OSError:
            logging.exception('Could not save the readings history')
    return samples


def _mean(values):
    return sum(values) / len(values)


def trend(samples, key, now=None):
    """UP, FLAT or DOWN for key, or None while there is not enough history."""
    now = time.time() if now is None else now
    window, threshold = TRENDS[key]
    points = [(s['time'], s[key]) for s in samples
              if isinstance(s.get(key), (int, float)) and 0 <= now - s['time'] <= window + AVERAGE]
    if not points:
        return None
    newest = points[-1][0]
    if now - newest > 2 * SAMPLE_EVERY + 60:
        return None  # the sensor or the weather has stopped updating
    start = max(points[0][0], now - window - AVERAGE / 2)
    old = [p for p in points if p[0] <= start + AVERAGE]
    new = [p for p in points if p[0] >= newest - AVERAGE]
    span = _mean([t for t, _ in new]) - _mean([t for t, _ in old])
    if span < MIN_SPAN - AVERAGE:
        return None
    # Scale a shorter history (after a restart) up to the full window
    change = (_mean([v for _, v in new]) - _mean([v for _, v in old])) * window / max(span, 1)
    if change >= threshold:
        return UP
    if change <= -threshold:
        return DOWN
    return FLAT
