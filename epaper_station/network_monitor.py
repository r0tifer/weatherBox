# -*- coding:utf-8 -*-

# Decides when the station runs its own WiFi hotspot. This is the only code that changes the
# WiFi radio; the web app queues requests here instead of calling nmcli itself, because the
# Pi 3 has one radio and can't be a hotspot and a WiFi client at the same time.
#
#   starting --(network up)--------------------------------------> online
#   starting --(nothing after BOOT_GRACE)------------------------> hotspot
#   online   --(network lost)------------------------------------> offline
#   offline  --(still down after OFFLINE_BEFORE_HOTSPOT)---------> hotspot
#   hotspot  --(ethernet up, or saved WiFi joined on retry)------> online
#   any      --(connect request)--> connecting --> online, or back to hotspot on failure

import logging
import queue
import time

log = logging.getLogger(__name__)


class NetworkMonitor(object):
    POLL_INTERVAL = 10
    BOOT_GRACE = 90
    OFFLINE_BEFORE_HOTSPOT = 300
    HOTSPOT_RETRY = 300
    CONNECT_TIMEOUT = 45
    FORCED_HOTSPOT_IDLE = 900
    MESSAGE_TTL = 600
    CONNECTED_TTL = 120   # "Connected to" only needs to be read once; then the box is free again

    def __init__(self, net, load_settings, publish, render, clock=time.monotonic,
                 wall_clock=time.time):
        self.net = net
        self.load_settings = load_settings
        self.publish = publish
        self.render = render
        self.clock = clock
        self.wall_clock = wall_clock  # for timestamps people read; clock() is for intervals
        self.requests = queue.Queue()

        self.mode = 'starting'
        self.forced = False
        self.started = clock()
        self.offline_since = None
        self.last_retry = None
        self.last_activity = clock()
        self.message_time = None
        self.message_ttl = self.MESSAGE_TTL
        self.connecting_ssid = None

    # -- Thread-safe requests (called from the web app and the GPIO button) -------------------

    def connect(self, ssid, psk='', security='wpa-psk', hidden=False):
        self.requests.put(('connect', {'ssid': ssid, 'psk': psk, 'security': security,
                                       'hidden': hidden}))

    def force_hotspot(self):
        self.requests.put(('force_hotspot', {}))

    def show_message(self, text, ttl=None):
        # Puts text in the screen's message box straight away (used by the button)
        self.requests.put(('show_message', {'text': text, 'ttl': ttl}))

    def rescan(self):
        self.requests.put(('rescan', {}))

    def touch(self):
        # Web activity keeps a forced hotspot alive
        self.last_activity = self.clock()

    # -- Main loop ---------------------------------------------------------------------------

    def run(self, stop_event):
        self._set_mode('starting')
        while not stop_event.is_set():
            try:
                request = self.requests.get(timeout=self.POLL_INTERVAL)
            except queue.Empty:
                request = None
            self.step(request)

    def step(self, request=None):
        try:
            if request:
                getattr(self, '_handle_' + request[0])(**request[1])
            while True:
                try:
                    name, kwargs = self.requests.get_nowait()
                except queue.Empty:
                    break
                getattr(self, '_handle_' + name)(**kwargs)
            self._tick()
        except Exception:
            # Never let one failed nmcli call kill the monitor thread
            log.exception('Network monitor step failed')

    def _tick(self):
        now = self.clock()
        if self.message_time is not None and now - self.message_time >= self.message_ttl:
            self.message_time = None
            self.publish(message='')

        if self.mode == 'hotspot':
            self._tick_hotspot(now)
            return

        if self.mode == 'connecting':
            # Only reached if a connect request failed part way through
            self._record_connect(self.connecting_ssid, False, 'error')
            self._after_failed_connect()
            return

        online = self.net.ethernet_connected() or self.net.wifi_connected()
        if self.mode == 'starting':
            if online:
                self._go_online()
            elif now - self.started >= self.BOOT_GRACE:
                self._start_hotspot('No network found')
        elif self.mode == 'online':
            if not online:
                self.offline_since = now
                self._set_mode('offline')
        elif self.mode == 'offline':
            if online:
                self._go_online()
            elif now - self.offline_since >= self.OFFLINE_BEFORE_HOTSPOT:
                self._start_hotspot('Network lost')

    def _tick_hotspot(self, now):
        if self.forced:
            if now - self.last_activity >= self.FORCED_HOTSPOT_IDLE:
                self.forced = False
                self._try_saved_networks()
            return
        if self.net.ethernet_connected():
            self.net.stop_hotspot()
            self._go_online()
        elif now - self.last_retry >= self.HOTSPOT_RETRY:
            if self.net.hotspot_clients():
                self.last_retry = now  # someone is using the wizard; don't pull the hotspot away
            else:
                self._try_saved_networks()

    # -- Request handlers --------------------------------------------------------------------

    def _handle_connect(self, ssid, psk, security, hidden):
        self.connecting_ssid = ssid
        self._set_message('Connecting to ' + ssid)
        self._set_mode('connecting')
        try:
            self.net.add_network(ssid, psk, security, hidden)
        except Exception as e:
            log.warning('Could not save network %s: %s', ssid, e)
            self._set_message('Could not save ' + ssid)
            self._record_connect(ssid, False, 'save')
            self._after_failed_connect()
            return

        self.net.stop_hotspot()
        if self.net.activate(ssid, self.CONNECT_TIMEOUT):
            self.forced = False
            # Set the message before the mode change so the render triggered by it shows the result
            self._set_message('Connected to {} {}'.format(ssid, self.net.current_ip()),
                              self.CONNECTED_TTL)
            self._record_connect(ssid, True)
            self._go_online()
        else:
            self._set_message('Could not join ' + ssid + '. Check the password.')
            self._record_connect(ssid, False, 'join')
            self._after_failed_connect()

    def _handle_force_hotspot(self):
        self.forced = True
        self.touch()
        if self.mode != 'hotspot':
            self._start_hotspot('Hotspot started manually')

    def _handle_show_message(self, text, ttl):
        self._set_message(text, ttl)
        self.render()

    def _handle_rescan(self):
        if self.mode == 'hotspot':
            self.net.stop_hotspot()
            self._start_hotspot()
        else:
            self.publish(scan_results=self._scan())

    # -- Helpers -----------------------------------------------------------------------------

    def _after_failed_connect(self):
        if self.net.ethernet_connected() or self.net.wifi_connected():
            self._go_online()
        else:
            self._start_hotspot()

    def _try_saved_networks(self):
        self.net.stop_hotspot()
        if self.net.ethernet_connected() or (self.net.saved_networks()
                                             and self.net.connect_saved(self.CONNECT_TIMEOUT)):
            self._go_online()
        else:
            self._start_hotspot()

    def _scan(self):
        try:
            return self.net.scan()
        except Exception as e:
            log.warning('WiFi scan failed: %s', e)
            return []

    def _start_hotspot(self, message=None):
        # Scan first: once the radio is a hotspot it can't see other networks
        scan_results = self._scan()
        cfg = self.load_settings()
        self.last_retry = self.clock()
        try:
            self.net.start_hotspot(cfg['hotspot_ssid'], cfg['hotspot_psk'])
        except Exception as e:
            log.error('Could not start hotspot: %s', e)
            self.offline_since = self.clock()  # try again after OFFLINE_BEFORE_HOTSPOT
            self._set_message('Hotspot failed: ' + str(e)[:60])
            self._set_mode('offline', scan_results=scan_results)
            return
        if message:
            self._set_message(message)
        if self.forced:
            self._set_mode('hotspot', scan_results=scan_results)  # ethernet may still be up
        else:
            self._set_mode('hotspot', scan_results=scan_results, ip='', ssid='')

    def _go_online(self):
        self.offline_since = None
        self._set_mode('online', ip=self.net.current_ip(), ssid=self.net.active_wifi_connection() or '')

    def _record_connect(self, ssid, ok, reason=''):
        # The WiFi page shows this, so someone back on the hotspot sees why joining failed
        self.connecting_ssid = None
        self.publish(last_connect={'ssid': ssid or '', 'ok': ok, 'reason': reason,
                                   'time': self.wall_clock()})

    def _set_message(self, message, ttl=None):
        self.message_time = self.clock()
        self.message_ttl = ttl or self.MESSAGE_TTL
        self.publish(message=message)

    def _set_mode(self, mode, **fields):
        changed = mode != self.mode
        self.mode = mode
        self.publish(mode=mode, forced=self.forced, **fields)
        if changed or mode in ('hotspot', 'connecting'):
            self.render()
