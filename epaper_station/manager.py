# -*- coding:utf-8 -*-

# Entry point for the epaper-station systemd service (python3 -m epaper_station.manager): runs the network monitor (hotspot
# fallback), the indoor sensor readings, the force-hotspot button and the management web app in one process.

import logging
import subprocess
import sys
import threading
import time

from . import netctl, runtime_state, sensors, settings
from .network_monitor import NetworkMonitor
from .webapp import create_app

RENDER_COMMAND = [sys.executable, '-m', 'epaper_station.render']
BUTTON_HOLD_SECONDS = 5
SENSOR_INTERVAL = 30
WEB_PORT = 80

log = logging.getLogger('epaper_station.manager')


def trigger_render():
    # Run in a thread so callers don't wait for the e-paper refresh; the render script's own
    # lock keeps it from clashing with the cron run
    threading.Thread(target=subprocess.run, args=(RENDER_COMMAND,),
                     kwargs={'timeout': 300, 'cwd': settings.PROJECT_DIR}, daemon=True).start()


class SensorPoller(object):
    # Reads the indoor sensors every SENSOR_INTERVAL seconds and publishes the reading for the
    # screen and web page. The SCD41 measures continuously, so it needs this long-running
    # process rather than the per-minute render. A sensor that fails is looked for again on
    # the next round; until then the last reading ages and the screen shows "Sensor error".
    def __init__(self, open_sensors, publish, clock=time.time):
        self.open_sensors = open_sensors
        self.publish = publish
        self.clock = clock
        self.sensors = None
        self.last_problem = None

    def _problem(self, text):
        if text != self.last_problem:  # log each new problem once, not every 30 s
            log.warning(text)
        self.last_problem = text

    def step(self):
        if self.sensors is None:
            try:
                found_sensors = self.open_sensors()
                found = found_sensors.detect()
            except (ImportError, OSError) as e:
                self._problem('Indoor sensors unavailable: {}'.format(e))
                return
            if not found:
                self._problem('No indoor sensors found on the I2C bus')
                return
            log.info('Indoor sensors: %s', ', '.join(found))
            self.sensors = found_sensors
        try:
            reading = self.sensors.read()
        except sensors.SensorError as e:
            self._problem(str(e))
            self.sensors = None
            return
        self.last_problem = None
        self.publish(indoor=dict(reading, time=self.clock()))

    def run(self, stop_event):
        while not stop_event.is_set():
            try:
                self.step()
            except Exception:
                log.exception('Sensor reading failed')
                self.sensors = None
            stop_event.wait(SENSOR_INTERVAL)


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
    poller = SensorPoller(lambda: sensors.IndoorSensors(sensors.I2CBus()), runtime_state.update)
    threading.Thread(target=poller.run, args=(stop_event,), name='indoor-sensors',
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
