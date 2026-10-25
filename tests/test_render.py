import datetime
import fcntl
import io
import json
from pathlib import Path
import threading
import time
import unittest
import urllib.request
from unittest import mock

from tests.helpers import TempStationTest
import Adafruit_DHT
import serial
from epaper_station import netctl, runtime_state, settings
from epaper_station import render as w
from epaper_station.waveshare_epaper import CMD_DRAW_BITMAP, CMD_DRAW_STRING

WEATHER = json.loads((Path(__file__).parent / 'fixtures/open_meteo.json').read_text())


def drawn():
    # Text and bitmaps sent to the display, after checking every frame's length and parity
    out = []
    for frame in serial.SENT:
        assert frame[1:3] == len(frame).to_bytes(2, 'big'), 'bad length'
        parity = 0
        for byte in frame[:-1]:
            parity ^= byte
        assert parity == frame[-1], 'bad parity'
        if frame[3] == CMD_DRAW_STRING:
            out.append(frame[8:-6].decode('gb2312'))
        elif frame[3] == CMD_DRAW_BITMAP:
            out.append('BMP:' + frame[8:-6].decode('ascii'))
    serial.SENT.clear()
    return out


class RenderTest(TempStationTest):
    def setUp(self):
        super().setUp()
        settings.save(place_name='Wasilla, Alaska, US', latitude=61.58, longitude=-149.44)
        for target, name, value in [(w, 'CACHE_DIR', self.tmp.name + '/cache'),
                                    (netctl, 'ntp_synced', lambda: True),
                                    (urllib.request, 'urlopen', self.fake_urlopen)]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.weather = WEATHER
        self.urls = []
        Adafruit_DHT.RESULT = (45.2, 21.3)
        serial.SENT.clear()

    def fake_urlopen(self, url, timeout=None):
        self.urls.append(url)
        if self.weather is None:
            raise OSError('offline')
        return io.BytesIO(json.dumps(self.weather).encode())

    def test_normal_screen(self):
        w.main()
        text = drawn()
        self.assertIn('BMP:SNOW.BMP', text)
        self.assertIn(datetime.datetime.now().strftime('%A'), text)
        self.assertIn('Wasilla', text)
        self.assertIn('13F 80%', text)
        self.assertIn('Wind 7 MPH N', text)
        self.assertIn('Temp 70F', text)
        self.assertIn('Humidity 45%', text)
        self.assertIn('temperature_unit=fahrenheit', self.urls[0])
        state = runtime_state.read()
        self.assertEqual(state['indoor'], {'temp': 70, 'humidity': 45, 'unit': 'F'})
        self.assertIsNotNone(state['last_render'])

    def test_metric(self):
        settings.save(units='metric')
        w.main()
        text = drawn()
        self.assertIn('wind_speed_unit=ms', self.urls[0])
        self.assertIn('13C 80%', text)
        self.assertIn('Wind 7 m/s N', text)
        self.assertIn('Temp 21C', text)

    def test_hotspot_screen(self):
        runtime_state.update(mode='hotspot', message='No network found')
        cfg = settings.load()
        w.main()
        text = drawn()
        self.assertEqual(self.urls, [])  # no fetch while the radio is a hotspot
        self.assertIn('WIFI SETUP', text)
        self.assertIn('Join: ' + cfg['hotspot_ssid'], text)
        self.assertIn('Password: ' + cfg['hotspot_psk'], text)
        self.assertIn('Open http://10.42.0.1', text)
        self.assertIn('No network found', ''.join(text))
        self.assertIn('Temp 70F', text)

    def test_cached_weather_when_offline(self):
        w.main()
        drawn()
        self.weather = None
        w.main()
        text = drawn()
        self.assertIn('13F 80%', text)
        self.assertIn('Weather as of', ''.join(text))
        self.assertIn('Weather is unavailable', runtime_state.read()['last_error'])

    def test_no_weather_and_sensor_error(self):
        self.weather = None
        Adafruit_DHT.RESULT = (None, None)
        w.main()
        text = drawn()
        self.assertIn('Sensor error', text)
        self.assertIn('Weather is unavailable', ''.join(text))

    def test_missing_sensor_library(self):
        with mock.patch.object(w, 'Adafruit_DHT', None):
            w.main()
        text = drawn()
        self.assertIn('Sensor error', text)
        self.assertIn('Wasilla', text)

    def test_clock_not_synced_warning(self):
        with mock.patch.object(netctl, 'ntp_synced', lambda: False):
            w.main()
        self.assertIn('Clock not synced', ''.join(drawn()))

    def test_lock_blocks_second_render(self):
        with open(runtime_state.lock_file('render.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            thread = threading.Thread(target=w.main)
            thread.start()
            time.sleep(0.3)
            self.assertEqual(serial.SENT, [])
        thread.join(5)
        self.assertIn('Wasilla', drawn())

    def test_long_international_town_fits_and_renders(self):
        name = 'München' * 20
        settings.save(place_name=name + ', Bavaria, DE')
        w.main()
        text = drawn()
        self.assertIn('BMP:SNOW.BMP', text)
        self.assertNotIn(name, text)
        self.assertIn('13F 80%', text)

    def test_corrupt_cache_does_not_break_screen(self):
        import os
        os.makedirs(w.CACHE_DIR, exist_ok=True)
        with open(w.cache_file(), 'w') as out:
            json.dump([], out)
        self.weather = None
        w.main()
        self.assertIn('Temp 70F', drawn())

    def test_wind_direction(self):
        self.assertEqual([w.wind_direction(d) for d in (0, 22, 23, 90, 180, 225, 270, 337, 338, 359)],
                         ['N', 'N', 'NE', 'E', 'S', 'SW', 'W', 'NW', 'N', 'N'])


if __name__ == '__main__':
    unittest.main()
