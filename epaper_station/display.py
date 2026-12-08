# -*- coding:utf-8 -*-

# Sends a finished screen image to the e-paper panel, choosing how. A partial update (no flash)
# redraws just the area that changed, so the clock can tick every minute. A full update
# (flashes, clears ghosting) runs after boot, when the screen switches between modes (normal,
# hotspot, notice) and at the top of every hour. The last frame is kept in /run, so the next
# render can tell what changed.

import datetime
import json
import logging
import os

from PIL import Image, ImageChops

from . import runtime_state
from .epd7in5_v2 import EPD, DisplayError, PiHardware  # noqa: F401  (DisplayError re-exported)

log = logging.getLogger('epaper_station.display')


def open_panel():
    return EPD(PiHardware())


def _frame_files():
    return (runtime_state.lock_file('last_frame.png'), runtime_state.lock_file('last_frame.json'))


def _load_last():
    image_file, info_file = _frame_files()
    try:
        with open(info_file, 'r') as in_file:
            info = json.load(in_file)
        with Image.open(image_file) as saved:
            previous = saved.convert('1')
        if previous.size != (800, 480) or not isinstance(info.get('last_full'), (int, float)):
            return None, None
        return previous, info
    except (OSError, ValueError, AttributeError):
        return None, None


def _forget():
    for path in _frame_files():
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def _save(image, mode, last_full):
    image_file, info_file = _frame_files()
    image.save(image_file)
    with open(info_file, 'w') as out_file:
        json.dump({'mode': mode, 'last_full': last_full}, out_file)


def _hourly_refresh_due(last_full, now):
    if now < last_full:
        return True  # the clock went backwards; the schedule can't be trusted
    last = datetime.datetime.fromtimestamp(last_full).replace(minute=0, second=0, microsecond=0)
    return datetime.datetime.fromtimestamp(now) >= last + datetime.timedelta(hours=1)


def plan(previous, info, image, mode, now):
    # Returns ('none' | 'partial' | 'full', changed box or None)
    if previous is None or info.get('mode') != mode or _hourly_refresh_due(info['last_full'], now):
        return 'full', None
    box = ImageChops.difference(previous.convert('L'), image.convert('L')).getbbox()
    if box is None:
        return 'none', None
    return 'partial', box


def show(image, mode, now, rotate_180=False):
    image = image.convert('1')
    if rotate_180:
        image = image.rotate(180)
    previous, info = _load_last()
    kind, box = plan(previous, info, image, mode, now)
    if kind == 'none':
        return kind
    panel = open_panel()
    try:
        if kind == 'full':
            panel.full(image)
        else:
            panel.partial(previous, image, box)
    except BaseException:
        # What the panel shows is unknown now, so the next update must be full
        _forget()
        raise
    finally:
        try:
            panel.sleep()
        except DisplayError:
            log.exception('Could not put the display to sleep')
    _save(image, mode, now if kind == 'full' else info['last_full'])
    return kind
