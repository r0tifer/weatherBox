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
from epaper_station import display, netctl, runtime_state, settings
from epaper_station import render as w

WEATHER = json.loads((Path(__file__).parent / 'fixtures/open_meteo.json').read_text())
NOW = datetime.datetime(2026, 10, 28, 9, 41)
INDOOR = {'temp_c': 21.3, 'humidity': 45.2, 'pressure_hpa': 1013.25, 'co2': 641}


class FakePanel(object):
    def __init__(self, log):
        self.log = log

    def full(self, image):
        self.log.append(('full', None, image))

    def partial(self, old_image, new_image, box):
        self.log.append(('partial', box, new_image))

    def sleep(self):
        pass


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class RenderTest(TempStationTest):
    def setUp(self):
        super().setUp()
        settings.save(place_name='Wasilla, Alaska, US', latitude=61.58, longitude=-149.44)
        self.updates = []
        self.now = NOW
        for target, name, value in [(w, 'CACHE_DIR', self.tmp.name + '/cache'),
                                    (w, 'now', lambda: self.now),
                                    (netctl, 'ntp_synced', lambda: True),
                                    (display, 'open_panel', lambda: FakePanel(self.updates)),
                                    (urllib.request, 'urlopen', self.fake_urlopen)]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.weather = WEATHER
        self.urls = []
        self.set_indoor(INDOOR)

    def set_indoor(self, reading, age=0):
        if reading is not None:
            reading = dict(reading, time=self.now.timestamp() - age)
        runtime_state.update(indoor=reading)

    def fake_urlopen(self, url, timeout=None):
        self.urls.append(url)
        if self.weather is None:
            raise OSError('offline')
        return io.BytesIO(json.dumps(self.weather).encode())

    def texts(self):
        canvas = w.main()
        self.check_layout(canvas)
        return [text for text, _ in canvas.texts]

    def check_layout(self, canvas):
        # Every string is on the screen and none overlaps another
        boxes = canvas.texts
        for text, box in boxes:
            self.assertTrue(0 <= box[0] and 0 <= box[1] and box[2] <= 800 and box[3] <= 480,
                            (text, box))
        for i, (text_a, a) in enumerate(boxes):
            for text_b, b in boxes[i + 1:]:
                self.assertFalse(overlaps(a, b), (text_a, a, text_b, b))

    def test_normal_screen(self):
        text = self.texts()
        self.assertIn('ICON:13n', text)
        self.assertIn('Wednesday', text)
        self.assertIn('09:41 AM', text)
        self.assertIn('2026-10-28', text)
        self.assertIn('Wasilla', text)
        self.assertIn('13°F  80%', text)
        self.assertIn('Snow', text)
        self.assertIn('Wind 7 MPH N', text)
        self.assertIn('INDOOR', text)
        self.assertIn('70°F  45%', text)
        self.assertIn('CO₂ 641 ppm', text)
        self.assertIn('29.92 inHg', text)
        self.assertIn('temperature_unit=fahrenheit', self.urls[0])
        self.assertEqual(self.updates[0][0], 'full')
        self.assertEqual(self.updates[0][2].size, (800, 480))
        self.assertIsNotNone(runtime_state.read()['last_render'])

    def test_metric(self):
        settings.save(units='metric')
        text = self.texts()
        self.assertIn('wind_speed_unit=ms', self.urls[0])
        self.assertIn('13°C  80%', text)
        self.assertIn('Wind 7 m/s N', text)
        self.assertIn('21°C  45%', text)
        self.assertIn('1013 hPa', text)

    def test_minute_tick_only_redraws_the_clock(self):
        w.main()
        self.now = NOW + datetime.timedelta(minutes=1)
        self.set_indoor(INDOOR)
        w.main()
        kind, box, _ = self.updates[-1]
        self.assertEqual(kind, 'partial')
        self.assertLess(box[3], w.HEADER_BOTTOM)

    def test_hotspot_screen(self):
        runtime_state.update(mode='hotspot', message='No network found')
        cfg = settings.load()
        text = self.texts()
        self.assertEqual(self.urls, [])  # no fetch while the radio is a hotspot
        self.assertIn('WIFI SETUP', text)
        self.assertIn('Join: ' + cfg['hotspot_ssid'], text)
        self.assertIn('Password: ' + cfg['hotspot_psk'], text)
        self.assertIn('Open http://10.42.0.1', text)
        self.assertIn('No network found', ' '.join(text))
        self.assertIn('70°F  45%', text)

    def test_switching_to_hotspot_is_a_full_update(self):
        w.main()
        runtime_state.update(mode='hotspot')
        w.main()
        self.assertEqual(self.updates[-1][0], 'full')

    def test_cached_weather_when_offline(self):
        w.main()
        self.weather = None
        text = self.texts()
        self.assertIn('13°F  80%', text)
        self.assertIn('Weather as of', ' '.join(text))
        self.assertIn('Weather is unavailable', runtime_state.read()['last_error'])

    def test_no_weather_and_sensor_error(self):
        self.weather = None
        self.set_indoor(None)
        text = self.texts()
        self.assertIn('Sensor error', text)
        self.assertIn('Weather is unavailable', ' '.join(text))

    def test_old_indoor_reading_is_a_sensor_error(self):
        self.set_indoor(INDOOR, age=301)
        self.assertIn('Sensor error', self.texts())

    def test_without_co2_or_pressure(self):
        self.set_indoor(dict(INDOOR, co2=None, pressure_hpa=None))
        text = self.texts()
        self.assertIn('70°F  45%', text)
        self.assertFalse([t for t in text if 'CO₂' in t or 'inHg' in t])

    def test_clock_not_synced_warning(self):
        with mock.patch.object(netctl, 'ntp_synced', lambda: False):
            self.assertIn('Clock not synced', ' '.join(self.texts()))

    def test_long_messages_stay_in_their_box(self):
        runtime_state.update(message='Could not join the network "' + 'Very long name ' * 8 +
                             '". Check the password and try again.')
        with mock.patch.object(netctl, 'ntp_synced', lambda: False):
            self.texts()  # check_layout does the work

    def test_lock_blocks_second_render(self):
        with open(runtime_state.lock_file('render.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            thread = threading.Thread(target=w.main)
            thread.start()
            time.sleep(0.3)
            self.assertEqual(self.updates, [])
        thread.join(5)
        self.assertEqual(len(self.updates), 1)

    def test_long_international_town_fits_and_renders(self):
        name = 'München' * 20
        settings.save(place_name=name + ', Bavaria, DE')
        text = self.texts()
        self.assertIn('ICON:13n', text)
        self.assertNotIn(name, text)
        self.assertTrue([t for t in text if t.startswith('München') and t.endswith('…')])
        self.assertIn('13°F  80%', text)

    def test_corrupt_cache_does_not_break_screen(self):
        import os
        os.makedirs(w.CACHE_DIR, exist_ok=True)
        with open(w.cache_file(), 'w') as out:
            json.dump([], out)
        self.weather = None
        self.assertIn('70°F  45%', self.texts())

    def test_rotation_setting(self):
        # For a panel mounted upside down in the box
        w.main()
        settings.save(display_rotate_180=True)
        w.main()
        upright, rotated = self.updates[0][2], self.updates[-1][2]
        self.assertEqual(rotated.tobytes(), upright.rotate(180).tobytes())

    def test_wind_direction(self):
        self.assertEqual([w.wind_direction(d) for d in (0, 22, 23, 90, 180, 225, 270, 337, 338, 359)],
                         ['N', 'N', 'NE', 'E', 'S', 'SW', 'W', 'NW', 'N', 'N'])


if __name__ == '__main__':
    unittest.main()
