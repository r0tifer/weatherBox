# -*- coding:utf-8 -*-

# Sends a finished 800x480 frame to the e-paper panel, choosing between no update, a partial
# refresh of the area that changed (no flash) and a full refresh (flashes, clears ghosting).
# The last frame and when the last full refresh ran are kept in /run, so the choice survives
# between the per-minute render runs and resets on every boot.

import json
import logging
import os
import time

from PIL import ImageChops

from . import runtime_state

log = logging.getLogger(__name__)


def frame_file():
    return os.path.join(runtime_state.STATE_DIR, 'last_frame.png')


def meta_file():
    return os.path.join(runtime_state.STATE_DIR, 'last_frame.json')


def _load_last():
    from PIL import Image
    try:
        with open(meta_file()) as in_file:
            meta = json.load(in_file)
        image = Image.open(frame_file())
        image.load()
        return image.convert('1'), meta
    except (OSError, ValueError):
        return None, None


def _save(image, meta):
    os.makedirs(runtime_state.STATE_DIR, exist_ok=True)
    image.save(frame_file())
    with open(meta_file(), 'w') as out_file:
        json.dump(meta, out_file)


def forget():
    for path in (frame_file(), meta_file()):
        try:
            os.unlink(path)
        except OSError:
            pass


def plan(image, mode, last, meta, now, partial=True, full_every=3600, slow_every=300):
    """Decide how to show image. Returns ('none' | 'full' | 'partial', box or None)."""
    if last is None or meta is None or meta.get('mode') != mode or last.size != image.size:
        return 'full', None
    box = ImageChops.difference(last.convert('1'), image.convert('1')).getbbox()
    if box is None:
        return 'none', None
    since_full = now - meta.get('last_full', 0)
    if since_full >= full_every or since_full < 0:
        return 'full', None
    if partial:
        return 'partial', box
    # Without partial refresh, every update flashes, so only refresh every few minutes
    return ('full', None) if since_full >= slow_every else ('none', None)


def show(image, mode, cfg, panel_factory=None, now=None):
    """Update the panel with image. mode is the screen mode (normal, hotspot, ...)."""
    now = time.time() if now is None else now
    last, meta = _load_last()
    action, box = plan(image, mode, last, meta, now, partial=cfg.get('partial_refresh', True),
                       full_every=60 * cfg.get('full_refresh_minutes', 60))
    if action == 'none':
        return action
    if panel_factory is None:
        from .epd7in5_v2 import EPD
        panel_factory = EPD
    panel = panel_factory()
    try:
        panel.open()
        if action == 'full':
            panel.init()
            panel.display(image)
            meta = {'mode': mode, 'last_full': now}
        else:
            panel.init_part()
            panel.display_partial(last, image, box)
            meta = dict(meta, mode=mode)
        panel.sleep()
    except BaseException:
        # The panel may now show anything: make the next update a full refresh
        forget()
        raise
    finally:
        try:
            panel.close()
        except Exception:
            log.exception('Could not release the display pins')
    _save(image, meta)
    return action
