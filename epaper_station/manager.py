# -*- coding:utf-8 -*-

# Entry point for the epaper-station systemd service (python3 -m epaper_station.manager): runs the network monitor (hotspot
# fallback), the force-hotspot button and the management web app in one process.

import logging
import subprocess
import sys
import threading

from . import netctl, runtime_state, settings
from .network_monitor import NetworkMonitor
from .webapp import create_app

RENDER_COMMAND = [sys.executable, '-m', 'epaper_station.render']
BUTTON_HOLD_SECONDS = 5
WEB_PORT = 80

log = logging.getLogger('epaper_station.manager')


def trigger_render():
    # Run in a thread so callers don't wait for the e-paper refresh; the render script's own
    # lock keeps it from clashing with the cron run
    threading.Thread(target=subprocess.run, args=(RENDER_COMMAND,),
                     kwargs={'timeout': 300, 'cwd': settings.PROJECT_DIR}, daemon=True).start()


def start_button(monitor, pin):
    try:
        from gpiozero import Button
    except ImportError:
        log.warning('gpiozero is not installed; the force-hotspot button is disabled')
        return None
    try:
        button = Button(pin, hold_time=BUTTON_HOLD_SECONDS)
    except Exception as e:
        log.warning('Could not set up the button on GPIO %s: %s', pin, e)
        return None
    button.when_held = monitor.force_hotspot
    return button


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s')
    cfg = settings.load()

    # Recent Raspberry Pi OS keeps WiFi blocked until a country is set
    try:
        netctl.set_wifi_country(cfg['wifi_country'])
    except (ValueError, netctl.NetError) as e:
        log.warning('Could not set the WiFi country: %s', e)

    monitor = NetworkMonitor(netctl, settings.load, runtime_state.update, trigger_render)
    stop_event = threading.Event()
    threading.Thread(target=monitor.run, args=(stop_event,), name='network-monitor',
                     daemon=True).start()
    button = start_button(monitor, cfg['button_gpio'])  # keep a reference so it stays active

    app = create_app(monitor, trigger_render)
    try:
        from waitress import serve
        serve(app, host='0.0.0.0', port=WEB_PORT, threads=4)
    except ImportError:
        app.run(host='0.0.0.0', port=WEB_PORT, threaded=True)
    finally:
        stop_event.set()
        if button:
            button.close()


if __name__ == '__main__':
    main()
