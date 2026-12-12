# -*- coding:utf-8 -*-

# The station's one button. How long it is held picks the action, and the screen's message box
# counts up through the choices while it is held:
#   under 5 s   show the network address
#   5 s         WiFi setup (hotspot)
#   10 s        shut down, ending on a "Safe to unplug" screen
#   20 s        factory reset, which waits for a second press to confirm
# 15 s is kept free for CO2 calibration (docs/roadmap Phase 4).

import logging
import threading
import time

from . import settings

HOTSPOT_HOLD = 5
SHUTDOWN_HOLD = 10
RESET_HOLD = 20
CONFIRM_WINDOW = 15     # seconds to press again after a reset hold; the screen takes a few to show it
CONFIRM_IGNORE = 1      # a press this soon after the reset hold is switch bounce, not a confirmation
INFO_TTL = 60           # seconds the address stays in the message box
PROMPT_TTL = 30

STAGES = ((RESET_HOLD, 'reset', 'Release now to reset to factory settings'),
          (SHUTDOWN_HOLD, 'shutdown', 'Release now to shut down'),
          (HOTSPOT_HOLD, 'hotspot', 'Release now for WiFi setup'))

CONFIRM_PROMPT = 'Press the button again to erase WiFi and settings. Wait to cancel.'
CANCELLED = 'Factory reset cancelled'

log = logging.getLogger('epaper_station.buttons')


def stage_for(seconds):
    for hold, stage, _ in STAGES:
        if seconds >= hold:
            return stage
    return 'short'


class Gestures(object):
    """Turns press, hold and release events into actions. show_message(text, ttl) writes to the
    screen; actions has network_summary(), shutdown() and factory_reset(); start_hotspot() is
    the network monitor's force_hotspot."""

    def __init__(self, show_message, start_hotspot, actions, clock=time.monotonic):
        self.show_message = show_message
        self.start_hotspot = start_hotspot
        self.actions = actions
        self.clock = clock
        self.lock = threading.Lock()
        self.pressed_at = None
        self.shown_stage = None
        self.armed_at = None   # when a reset hold ended; a second press confirms

    def pressed(self):
        with self.lock:
            self.pressed_at = self.clock()
            self.shown_stage = None

    def held(self):
        # Called about once a second while the button is down
        with self.lock:
            if self.pressed_at is None or self.armed_at is not None:
                return
            stage = stage_for(self.clock() - self.pressed_at)
            if stage == self.shown_stage or stage == 'short':
                return
            self.shown_stage = stage
            text = next(t for _, s, t in STAGES if s == stage)
        self.show_message(text, PROMPT_TTL)

    def released(self):
        with self.lock:
            if self.pressed_at is None:
                return
            now = self.clock()
            stage = stage_for(now - self.pressed_at)
            self.pressed_at = None
            armed_at, self.armed_at = self.armed_at, None
            if armed_at is not None and now - armed_at < CONFIRM_IGNORE:
                self.armed_at = armed_at  # bounce from the reset hold itself
                return
            if stage == 'reset':
                self.armed_at = now
        log.info('Button released: %s%s', stage, ' (confirming reset)' if armed_at else '')
        if armed_at is not None:
            if stage == 'short' and now - armed_at <= CONFIRM_WINDOW:
                self.actions.factory_reset()
            else:
                self.show_message(CANCELLED, INFO_TTL)
        elif stage == 'short':
            self.show_message(self.actions.network_summary(), INFO_TTL)
        elif stage == 'hotspot':
            self.start_hotspot()
        elif stage == 'shutdown':
            self.actions.shutdown()
        elif stage == 'reset':
            self.show_message(CONFIRM_PROMPT, CONFIRM_WINDOW)

    def tick(self):
        # Called about once a second: a reset that wasn't confirmed in time is cancelled
        with self.lock:
            expired = (self.armed_at is not None and self.pressed_at is None and
                       self.clock() - self.armed_at > CONFIRM_WINDOW)
            if expired:
                self.armed_at = None
        if expired:
            self.show_message(CANCELLED, INFO_TTL)

    def run(self, stop_event):
        while not stop_event.wait(1):
            try:
                self.tick()
            except Exception:
                log.exception('Button tick failed')


def start_button(gestures, pin, stop_event):
    if pin in settings.RESERVED_GPIO:
        log.warning('GPIO %s is used by the display or sensors; the button is disabled. '
                    'Set button_gpio in config.json (27 is the default).', pin)
        return None
    try:
        from gpiozero import Button
    except ImportError:
        log.warning('gpiozero is not installed; the button is disabled')
        return None
    try:
        button = Button(pin, hold_time=1, hold_repeat=True, bounce_time=0.05)
    except Exception as e:
        log.warning('Could not set up the button on GPIO %s: %s', pin, e)
        return None
    button.when_pressed = gestures.pressed
    button.when_held = gestures.held
    button.when_released = gestures.released
    threading.Thread(target=gestures.run, args=(stop_event,), name='button', daemon=True).start()
    return button
