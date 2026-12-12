# -*- coding:utf-8 -*-

# Entry point for the epaper-station systemd service (python3 -m epaper_station.manager): runs the network monitor (hotspot
# fallback), the indoor sensors, the button and the management web app in one process.

import logging
import threading
import time

from . import netctl, runtime_state, settings
from .buttons import Gestures, start_button
from .network_monitor import NetworkMonitor
from .station_actions import StationActions, trigger_render
from .webapp import create_app

WEB_PORT = 80
SENSOR_INTERVAL = 30       # seconds between indoor readings
SENSOR_REDETECT = 300      # seconds between looks for a missing sensor

log = logging.getLogger('epaper_station.manager')


def sensor_loop(sensors, publish, stop_event, clock=time.monotonic, wall_clock=time.time):
    # Reads the indoor sensors every SENSOR_INTERVAL and publishes the result for render.py.
    # A sensor that is missing or fails is looked for again every SENSOR_REDETECT seconds.
    last_detect = None
    while not stop_event.is_set():
        try:
            if last_detect is None or (len(sensors.found()) < 2 and
                                       clock() - last_detect >= SENSOR_REDETECT):
                last_detect = clock()
                found = sensors.detect()
                log.info('Indoor sensors found: %s', ', '.join(found) or 'none')
                publish(sensors_found=found)
                if 'SCD41' in found:
                    stop_event.wait(6)  # the SCD41's first reading takes 5 s
            reading = sensors.read()
            reading['time'] = wall_clock()
            publish(sensors=reading, sensors_found=sensors.found())
        except Exception:
            log.exception('Sensor read failed')
        stop_event.wait(SENSOR_INTERVAL)


def start_sensors(publish, stop_event):
    from . import sensors as sensors_mod
    try:
        sensors = sensors_mod.Sensors(sensors_mod.I2CBus())
    except Exception as e:
        log.warning('I2C is not available, so there are no indoor readings: %s', e)
        publish(sensors_found=[])
        return None
    thread = threading.Thread(target=sensor_loop, args=(sensors, publish, stop_event),
                              name='sensors', daemon=True)
    thread.start()
    return thread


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
    start_sensors(runtime_state.update, stop_event)
    actions = StationActions()
    gestures = Gestures(monitor.show_message, monitor.force_hotspot, actions)
    button = start_button(gestures, cfg['button_gpio'], stop_event)  # keep a reference so it stays active

    app = create_app(monitor, trigger_render, actions=actions)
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
