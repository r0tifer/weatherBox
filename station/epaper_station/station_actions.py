# -*- coding:utf-8 -*-

# Things the button and the Status page both do: say which network the station is on, shut down
# safely and reset to factory settings. Shutting down and resetting first draw a full-screen
# notice, which e-paper keeps after the power is removed.

import logging
import os
import subprocess
import sys
import threading

from . import netctl, runtime_state, settings

RENDER_COMMAND = [sys.executable, '-m', 'epaper_station.render']
RENDER_TIMEOUT = 300
# Location-specific files that a factory reset removes (weather, IP location guess, trends)
CACHE_DIR = '/var/lib/epaper_clock'
RESET_CACHE_FILES = ('last_weather.json', 'ip_location.json', 'history.json')
GIFT_NOTE_MAX = 80  # characters; the welcome screen has one line for the note

log = logging.getLogger('epaper_station.actions')


def trigger_render():
    # Run in a thread so callers don't wait for the e-paper refresh; the render script's own
    # lock keeps it from clashing with the cron run
    threading.Thread(target=render_now, daemon=True).start()


def render_now():
    try:
        subprocess.run(RENDER_COMMAND, timeout=RENDER_TIMEOUT, cwd=settings.PROJECT_DIR)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning('Could not draw the screen: %s', e)


class StationActions(object):
    def __init__(self, net=netctl, settings_mod=settings, state_mod=runtime_state,
                 render=render_now, cache_dir=CACHE_DIR):
        self.net = net
        self.settings = settings_mod
        self.state = state_mod
        self.render = render
        self.cache_dir = cache_dir

    def network_summary(self):
        # One line for the screen's message box, e.g. "IP 10.0.1.126 on Home (weatherbox.local)"
        if self.state.read()['mode'] == 'hotspot':
            return 'WiFi setup is on. Join {}'.format(self.settings.load()['hotspot_ssid'])
        try:
            ip = self.net.current_ip()
            ssid = self.net.active_wifi_connection()
            host = self.net.hostname()
        except Exception as e:
            log.warning('Could not read the network state: %s', e)
            return 'Could not read the network state'
        if not ip:
            return 'No network connection'
        where = ' on ' + ssid if ssid and ssid != netctl.HOTSPOT_CON else ' by cable'
        return 'IP {}{} ({}.local)'.format(ip, where, host)

    def show_notice(self, kind):
        # Draw a full-screen notice and wait for the screen to finish
        self.state.update(notice=kind)
        self.render()

    def shutdown(self):
        log.info('Shutting down')
        self.show_notice('shutdown')
        self.net.shutdown()

    def factory_reset(self):
        log.warning('Factory reset: forgetting WiFi networks and settings')
        self.show_notice('reset')
        self.erase()
        self.net.reboot()

    def get_ready_to_gift(self, note=''):
        # A factory reset that ends on the welcome screen and powers off instead of restarting,
        # so the station can be unplugged and wrapped. The next boot starts the WiFi setup.
        log.warning('Getting ready to gift: forgetting WiFi networks and settings')
        self.erase()
        note = ' '.join(note.split())[:GIFT_NOTE_MAX]
        self.state.update(gift_note=note)
        self.show_notice('welcome')
        self.net.shutdown()

    def erase(self):
        try:
            self.net.forget_all_networks()
        except Exception:
            log.exception('Could not forget every WiFi network')
        self.settings.factory_reset()
        for name in RESET_CACHE_FILES:
            try:
                os.remove(os.path.join(self.cache_dir, name))
            except FileNotFoundError:
                pass
            except OSError as e:
                log.warning('Could not remove %s: %s', name, e)
