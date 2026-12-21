import datetime
import fcntl
import io
import json
import os
from pathlib import Path
import threading
import time
import unittest
import urllib.request
from unittest import mock

from PIL import Image

from tests.helpers import TempStationTest
from epaper_station import display, netctl, runtime_state, settings
from epaper_station import render as w

WEATHER = json.loads((Path(__file__).parent / 'fixtures/open_meteo.json').read_text())
SENSORS = {'temp_c': 21.3, 'humidity': 45.2, 'pressure_hpa': 1013.25, 'co2': 640}


class RenderTest(TempStationTest):
    def setUp(self):
        super().setUp()
        settings.save(place_name='Wasilla, Alaska, US', latitude=61.58, longitude=-149.44)
        self.shown = []
        self.text = []
        real_text = w.ImageDraw.ImageDraw.text

        def record_text(draw, xy, text, *args, **kwargs):
            self.text.append(text)
            return real_text(draw, xy, text, *args, **kwargs)

        for target, name, value in [(w, 'CACHE_DIR', self.tmp.name + '/cache'),
                                    (netctl, 'ntp_synced', lambda: True),
                                    (urllib.request, 'urlopen', self.fake_urlopen),
                                    (display, 'show', self.fake_show),
                                    (w.ImageDraw.ImageDraw, 'text', record_text)]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.weather = WEATHER
        self.urls = []
        runtime_state.update(sensors=dict(SENSORS, time=time.time()))

    def fake_urlopen(self, url, timeout=None):
        self.urls.append(url)
        if self.weather is None:
            raise OSError('offline')
        return io.BytesIO(json.dumps(self.weather).encode())

    def fake_show(self, image, mode, cfg):
        self.shown.append((image, mode))
        return 'full'

    def drawn(self):
        text, self.text = self.text, []
        return text

    def age_cache(self, seconds):
        with open(w.cache_file()) as in_file:
            cached = json.load(in_file)
        cached['fetched'] -= seconds
        with open(w.cache_file(), 'w') as out_file:
            json.dump(cached, out_file)

    def test_normal_screen(self):
        w.main()
        text = self.drawn()
        image, mode = self.shown[0]
        self.assertEqual((image.size, image.mode, mode), ((800, 480), '1', 'normal'))
        self.assertIn(datetime.datetime.now().strftime('%A'), text)
        self.assertIn('Wasilla', text)
        self.assertIn('13°F', text)
        self.assertIn('Humidity 80%', text)
        self.assertIn('Wind 7 mph N', text)
        self.assertIn('70°F', text)
        self.assertIn('45%', text)
        self.assertIn('CO₂ 640 ppm', text)
        self.assertIn('29.92 inHg', text)
        self.assertIn('temperature_unit=fahrenheit', self.urls[0])
        state = runtime_state.read()
        self.assertEqual(state['indoor'], {'temp': 70, 'humidity': 45, 'unit': 'F', 'co2': 640,
                                           'pressure': '29.92 inHg'})
        self.assertIsNotNone(state['last_render'])

    def test_metric(self):
        settings.save(units='metric')
        w.main()
        text = self.drawn()
        self.assertIn('wind_speed_unit=ms', self.urls[0])
        self.assertIn('13°C', text)
        self.assertIn('Wind 7 m/s N', text)
        self.assertIn('21°C', text)
        self.assertIn('45%', text)
        self.assertIn('1013 hPa', text)

    def test_rotate_180(self):
        fixed = mock.Mock(wraps=datetime)
        fixed.datetime.now.return_value = datetime.datetime(2026, 12, 24, 10, 42)
        with mock.patch.object(w, 'datetime', fixed):
            w.main()
            upright = self.shown[-1][0]
            settings.save(rotate_180=True)
            w.main()
        rotated, mode = self.shown[-1]
        self.assertEqual(mode, 'normal-rotated')
        self.assertEqual(rotated.tobytes(), upright.rotate(180).tobytes())

    def test_notice_replaces_the_screen(self):
        settings.save(rotate_180=True)
        runtime_state.update(notice='shutdown')
        w.main()
        image, mode = self.shown[-1]
        self.assertEqual(mode, 'notice-shutdown-rotated')
        self.assertIn('Safe to unplug', self.drawn())
        self.assertEqual(self.urls, [])

    def test_welcome_screen(self):
        settings.save(rotate_180=True)
        runtime_state.update(notice='welcome')
        w.main()
        image, mode = self.shown[-1]
        self.assertEqual(mode, 'notice-welcome-rotated')
        text = self.drawn()
        for words in ('Hello!', 'Plug me in', 'Join my WiFi', 'Pick your town',
                      'The card in the box shows you how.'):
            self.assertIn(words, text)
        self.assertEqual(self.urls, [])

    def test_welcome_screen_note_replaces_the_bottom_line(self):
        runtime_state.update(notice='welcome', gift_note='Merry Christmas, Dad! Love, Mike')
        w.main()
        text = self.drawn()
        self.assertIn('Merry Christmas, Dad! Love, Mike', text)
        self.assertNotIn('The card in the box shows you how.', text)

    def test_welcome_cloud_is_an_outline(self):
        from epaper_station import welcome
        self.assertEqual(welcome.outline(['###', '###', '###']), ['###', '#.#', '###'])
        self.assertEqual(welcome.outline(welcome.CLOUD)[5], '#..................#')

    def test_clock_format_follows_units(self):
        moment = datetime.datetime(2026, 12, 24, 7, 5)
        self.assertEqual(w.clock_text(moment, 'imperial'), '7:05 AM')
        self.assertEqual(w.clock_text(moment, 'metric'), '07:05')

    def test_hotspot_screen(self):
        runtime_state.update(mode='hotspot', message='No network found')
        cfg = settings.load()
        w.main()
        text = self.drawn()
        self.assertEqual(self.urls, [])  # no fetch while the radio is a hotspot
        self.assertEqual(self.shown[0][1], 'hotspot')
        self.assertIn('WiFi setup', text)
        self.assertIn('1. Join WiFi: ' + cfg['hotspot_ssid'], text)
        self.assertIn('2. Password: ' + cfg['hotspot_psk'], text)
        self.assertIn('3. Open http://10.42.0.1', text)
        self.assertIn('4. Log in with the same password', text)
        self.assertIn('No network found', text)
        settings.save(admin_password_hash='hash')
        w.main()
        self.assertIn('4. Log in with your admin password', self.drawn())
        self.assertIn('70°F', text)

    def test_weather_is_fetched_at_most_every_ten_minutes(self):
        w.main()
        w.main()
        self.assertEqual(len(self.urls), 1)
        self.assertIn('13°F', self.drawn())
        self.age_cache(w.WEATHER_REFRESH)
        w.main()
        self.assertEqual(len(self.urls), 2)

    def test_changing_units_fetches_again(self):
        w.main()
        settings.save(units='metric')
        w.main()
        self.assertEqual(len(self.urls), 2)

    def test_cached_weather_when_offline(self):
        w.main()
        self.age_cache(w.WEATHER_REFRESH)
        self.drawn()
        self.weather = None
        w.main()
        text = self.drawn()
        self.assertIn('13°F', text)
        self.assertTrue(any(t.startswith('Weather as of') for t in text), text)
        self.assertIn('Weather is unavailable', runtime_state.read()['last_error'])

    def test_unexpected_fetch_error_still_draws_the_screen(self):
        # http.client.IncompleteRead is not an OSError; it used to end the render run
        import http.client
        with mock.patch.object(urllib.request, 'urlopen',
                               side_effect=http.client.IncompleteRead(b'')):
            w.main()
        self.assertEqual(len(self.shown), 1)
        self.assertIn('Weather is unavailable. Try again later.', ' '.join(self.drawn()))

    def test_no_weather_and_sensor_error(self):
        self.weather = None
        runtime_state.update(sensors=None)
        w.main()
        text = self.drawn()
        self.assertIn('Sensor error', text)
        self.assertIn('No weather yet', text)
        self.assertIn('Weather is unavailable. Try again later.', ' '.join(text))

    def test_stale_sensor_reading_shows_sensor_error(self):
        runtime_state.update(sensors=dict(SENSORS, time=time.time() - w.SENSOR_MAX_AGE - 1))
        w.main()
        self.assertIn('Sensor error', self.drawn())
        self.assertIsNone(runtime_state.read()['indoor'])

    def test_missing_co2_sensor(self):
        runtime_state.update(sensors=dict(SENSORS, co2=None, humidity=None, time=time.time()))
        w.main()
        text = self.drawn()
        self.assertIn('70°F', text)
        self.assertIn('29.92 inHg', text)
        self.assertFalse(any('CO₂' in t for t in text))

    def test_clock_not_synced_warning(self):
        with mock.patch.object(netctl, 'ntp_synced', lambda: False):
            w.main()
        self.assertIn('Clock not synced', self.drawn())

    def test_display_failure_is_recorded(self):
        with mock.patch.object(display, 'show', side_effect=OSError('no SPI')):
            w.main()
        self.assertIn('Screen update failed', runtime_state.read()['last_error'])

    def test_lock_blocks_second_render(self):
        with open(runtime_state.lock_file('render.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            thread = threading.Thread(target=w.main)
            thread.start()
            time.sleep(0.3)
            self.assertEqual(self.shown, [])
        thread.join(5)
        self.assertEqual(len(self.shown), 1)

    def test_long_international_town_fits(self):
        name = 'München' * 20
        settings.save(place_name=name + ', Bavaria, DE')
        w.main()
        text = self.drawn()
        self.assertNotIn(name, text)
        self.assertTrue(any(t.startswith('München') and t.endswith('…') for t in text))
        self.assertIn('13°F', text)

    def test_every_text_fits_the_screen(self):
        draw = w.ImageDraw.Draw(Image.new('1', (800, 480)))
        settings.save(place_name='Llanfairpwllgwyngyllgogerychwyrndrobwllllantysiliogogogoch, Wales, GB')
        runtime_state.update(message='Could not join A Very Long Network Name Indeed. Check the password.')
        with mock.patch.object(netctl, 'ntp_synced', lambda: False):
            w.main()
        for t in self.drawn():
            self.assertLessEqual(draw.textlength(t, font=w.font(26)), 800, t)

    def test_corrupt_cache_does_not_break_screen(self):
        os.makedirs(w.CACHE_DIR, exist_ok=True)
        with open(w.cache_file(), 'w') as out:
            json.dump([], out)
        self.weather = None
        w.main()
        self.assertIn('70°F', self.drawn())

    def test_every_icon_draws(self):
        from epaper_station import icons, weather
        for code in weather.ICON_BITMAPS:
            for suffix in 'dn':
                image = Image.new('1', (200, 200), 255)
                icons.draw(w.ImageDraw.Draw(image), code + suffix, 0, 0, 200)
                self.assertIsNotNone(image.point(lambda p: 255 - p).getbbox(), code + suffix)

    def test_trend_arrows_come_from_the_stored_history(self):
        from epaper_station import trends
        w.main()
        first = self.shown[-1][0]
        samples = trends.load(w.history_file())
        self.assertEqual(len(samples), 1)
        self.assertAlmostEqual(samples[0]['pressure_hpa'], 1013.25)
        self.assertAlmostEqual(samples[0]['indoor_c'], 21.3)
        self.assertAlmostEqual(samples[0]['outdoor_c'], (13 - 32) * 5 / 9)
        # Three hours of falling pressure and warming rooms, as if saved before a restart
        now = time.time()
        history = [{'time': now - 3 * 3600 + i * 300, 'pressure_hpa': 1016.0 - i * 0.1,
                    'indoor_c': 19.0 + i * 0.05, 'outdoor_c': -10.5} for i in range(36)]
        with open(w.history_file(), 'w') as out_file:
            json.dump(history, out_file)
        with mock.patch.object(w, 'draw_arrow', wraps=w.draw_arrow) as arrows:
            w.main()
        self.assertEqual([c.args[4] for c in arrows.call_args_list], ['flat', 'down', 'up'])
        self.assertNotEqual(first.tobytes(), self.shown[-1][0].tobytes())

    def test_broken_history_still_draws_the_screen(self):
        with mock.patch.object(w.trends, 'record', side_effect=RuntimeError('boom')):
            w.main()
        self.assertIn('70°F', self.drawn())

    def test_wind_direction(self):
        self.assertEqual([w.wind_direction(d) for d in (0, 22, 23, 90, 180, 225, 270, 337, 338, 359)],
                         ['N', 'N', 'NE', 'E', 'S', 'SW', 'W', 'NW', 'N', 'N'])


if __name__ == '__main__':
    unittest.main()
