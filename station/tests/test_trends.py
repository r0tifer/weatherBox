import json
import os
import tempfile
import unittest

from PIL import Image, ImageDraw

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from epaper_station import render, trends

HOUR = 3600
NOW = 1_800_000_000


def history(key, start_value, change_per_hour, hours, every=300, noise=0.0):
    # Samples every `every` seconds for `hours` hours up to NOW, alternating +/- noise
    count = int(hours * HOUR / every)
    return [{'time': NOW - (count - i) * every,
             key: start_value + change_per_hour * i * every / HOUR + (noise if i % 2 else -noise)}
            for i in range(count + 1)]


class TrendTest(unittest.TestCase):
    def test_pressure_rising_falling_steady(self):
        self.assertEqual(trends.trend(history('pressure_hpa', 1010, 0.5, 4), 'pressure_hpa', NOW), 'up')
        self.assertEqual(trends.trend(history('pressure_hpa', 1010, -0.5, 4), 'pressure_hpa', NOW), 'down')
        self.assertEqual(trends.trend(history('pressure_hpa', 1010, 0.1, 4), 'pressure_hpa', NOW), 'flat')

    def test_sensor_noise_alone_is_steady(self):
        # The BMP280 wobbles by about 0.12 hPa between readings
        samples = history('pressure_hpa', 1010, 0, 4, noise=0.15)
        self.assertEqual(trends.trend(samples, 'pressure_hpa', NOW), 'flat')

    def test_no_arrow_until_an_hour_of_history(self):
        self.assertIsNone(trends.trend(history('pressure_hpa', 1010, 2, 0.5), 'pressure_hpa', NOW))
        self.assertIsNone(trends.trend([], 'pressure_hpa', NOW))
        # After a restart, an hour of history is enough to tell a strong change
        self.assertEqual(trends.trend(history('pressure_hpa', 1010, 1, 1), 'pressure_hpa', NOW), 'up')

    def test_no_arrow_when_readings_stop(self):
        samples = history('indoor_c', 20, 2, 3)
        self.assertEqual(trends.trend(samples, 'indoor_c', NOW), 'up')
        self.assertIsNone(trends.trend(samples, 'indoor_c', NOW + HOUR))

    def test_temperature_uses_the_last_hour(self):
        # Warmed up hours ago, steady for the last hour
        samples = history('indoor_c', 18, 2, 3)[:-12] + \
            [{'time': NOW - HOUR + i * 300, 'indoor_c': 22} for i in range(13)]
        self.assertEqual(trends.trend(samples, 'indoor_c', NOW), 'flat')
        self.assertEqual(trends.trend(history('outdoor_c', -10, -1.5, 2), 'outdoor_c', NOW), 'down')

    def test_missing_values_are_ignored(self):
        samples = history('pressure_hpa', 1010, 0.5, 4)
        for sample in samples[::3]:
            sample['pressure_hpa'] = None
        self.assertEqual(trends.trend(samples, 'pressure_hpa', NOW), 'up')


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'cache', 'history.json')

    def test_records_every_five_minutes_and_survives_restarts(self):
        trends.record(self.path, now=NOW, pressure_hpa=1010.0, indoor_c=None)
        trends.record(self.path, now=NOW + 60, pressure_hpa=1011.0)
        samples = trends.record(self.path, now=NOW + 300, pressure_hpa=1012.0)
        self.assertEqual(samples, [{'time': NOW, 'pressure_hpa': 1010.0},
                                   {'time': NOW + 300, 'pressure_hpa': 1012.0}])
        self.assertEqual(trends.load(self.path), samples)

    def test_old_and_future_samples_are_dropped(self):
        trends.record(self.path, now=NOW, pressure_hpa=1000.0)
        samples = trends.record(self.path, now=NOW + trends.KEEP + 1, pressure_hpa=1010.0)
        self.assertEqual([s['pressure_hpa'] for s in samples], [1010.0])
        samples = trends.record(self.path, now=NOW, pressure_hpa=1020.0)  # clock went back
        self.assertEqual([s['pressure_hpa'] for s in samples], [1020.0])

    def test_corrupt_file_starts_over(self):
        os.makedirs(os.path.dirname(self.path))
        for content in ('not json', '{"a": 1}', '[1, {"time": "x"}]'):
            with open(self.path, 'w') as out_file:
                out_file.write(content)
            self.assertEqual(trends.record(self.path, now=NOW, indoor_c=20.0),
                             [{'time': NOW, 'indoor_c': 20.0}])
            os.unlink(self.path)

    def test_nothing_to_record(self):
        self.assertEqual(trends.record(self.path, now=NOW, indoor_c=None), [])
        self.assertFalse(os.path.exists(self.path))


class ArrowTest(unittest.TestCase):
    def test_arrows_point_the_right_way(self):
        def ink(direction):
            image = Image.new('1', (40, 40), 255)
            width = render.draw_arrow(ImageDraw.Draw(image), 0, 0, 40, direction)
            return width, image.point(lambda p: 255 - p).getbbox(), image
        self.assertEqual(ink(None)[:2], (0, None))
        for direction in ('up', 'flat', 'down'):
            self.assertEqual(ink(direction)[0], 40)
        # The widest part (the head) is at the top for up, at the bottom for down
        _, _, up = ink('up')
        _, _, down = ink('down')
        def row_width(image, y):
            return sum(image.getpixel((x, y)) == 0 for x in range(40))
        self.assertGreater(row_width(up, 19), 2 * row_width(up, 35))
        self.assertGreater(row_width(down, 21), 2 * row_width(down, 5))
        _, box, _ = ink('flat')
        self.assertEqual((box[0], box[2]), (0, 40))


if __name__ == '__main__':
    unittest.main()
