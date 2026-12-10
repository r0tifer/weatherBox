import datetime
import json
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from tests.helpers import TempStationTest
from epaper_station import extras, render, runtime_state, settings

DAILY = [
    {'date': '2026-12-24', 'high': 18.4, 'low': 3.6, 'precipitation_probability': 30,
     'weather_code': 73, 'sunrise': '2026-12-24T10:14', 'sunset': '2026-12-24T15:42'},
    {'date': '2026-12-25', 'high': 20, 'low': 6, 'precipitation_probability': 0,
     'weather_code': 3, 'sunrise': '2026-12-25T10:15', 'sunset': '2026-12-25T15:43'},
]
WEATHER = {'units': 'imperial', 'daily': DAILY}


def at(hour, minute=0, day=24):
    return datetime.datetime(2026, 12, day, hour, minute)


class ForecastTest(unittest.TestCase):
    def test_morning_shows_today_and_sunrise(self):
        self.assertEqual(extras.forecast(WEATHER, at(8)),
                         ['Today', 'High 18°  Low 4°', '30% chance of snow', 'Sunrise 10:14 AM'])

    def test_afternoon_shows_sunset(self):
        self.assertEqual(extras.forecast(WEATHER, at(12))[-1], 'Sunset 3:42 PM')

    def test_evening_shows_tomorrow_and_next_sunrise(self):
        self.assertEqual(extras.forecast(WEATHER, at(19)),
                         ['Tomorrow', 'High 20°  Low 6°', 'Sunrise 10:15 AM'])

    def test_metric_times(self):
        self.assertEqual(extras.forecast(dict(WEATHER, units='metric'), at(12))[-1], 'Sunset 15:42')

    def test_rain_and_no_sun_events(self):
        day = dict(DAILY[0], weather_code=61, sunrise=None, sunset=None)
        self.assertEqual(extras.forecast({'units': 'metric', 'daily': [day]}, at(9)),
                         ['Today', 'High 18°  Low 4°', '30% chance of rain'])

    def test_no_forecast_for_the_day(self):
        self.assertIsNone(extras.forecast(WEATHER, at(9, day=27)))
        self.assertIsNone(extras.forecast({'daily': []}, at(9)))
        self.assertIsNone(extras.forecast(None, at(9)))


class DailyItemTest(TempStationTest):
    def test_words_and_quotes_alternate_by_day(self):
        kinds = {extras.daily_item(datetime.date(2026, 12, d))[0] for d in (24, 25)}
        self.assertEqual(kinds, {'word', 'quote'})

    def test_personal_message_for_the_date_wins(self):
        with open(extras.personal_file(), 'w') as out_file:
            json.dump({'12-25': 'Merry Christmas! Love, Mike'}, out_file)
        self.assertEqual(extras.daily_item(datetime.date(2026, 12, 25)),
                         ('personal', ['Merry Christmas! Love, Mike']))
        self.assertNotEqual(extras.daily_item(datetime.date(2026, 12, 24))[0], 'personal')

    def test_example_file_keys_are_dates(self):
        import os
        with open(os.path.join(os.path.dirname(extras.DAILY_FILE), '..', '..',
                               'personal.example.json'), encoding='utf-8') as in_file:
            example = json.load(in_file)
        for key in example:
            if not key.startswith('_'):
                datetime.datetime.strptime('2024-' + key, '%Y-%m-%d')

    def test_broken_personal_file_is_ignored(self):
        with open(extras.personal_file(), 'w') as out_file:
            out_file.write('{not json')
        with self.assertLogs('epaper_station.extras'):
            self.assertIn(extras.daily_item(datetime.date(2026, 12, 25))[0], ('word', 'quote'))

    def test_forecast_and_daily_item_take_turns(self):
        self.assertEqual(extras.choose(WEATHER, at(10, 3))[0], 'forecast')
        self.assertIn(extras.choose(WEATHER, at(10, 7))[0], ('word', 'quote'))
        self.assertEqual(extras.choose(WEATHER, at(10, 12))[0], 'forecast')
        # Without a forecast, the word or quote stays
        self.assertIn(extras.choose(None, at(10, 3))[0], ('word', 'quote'))

    def test_every_entry_fits_the_box(self):
        with open(extras.DAILY_FILE, encoding='utf-8') as in_file:
            data = json.load(in_file)
        draw = ImageDraw.Draw(Image.new('1', (800, 480)))
        x0, y0, x1, y1 = render.MESSAGE_BOX
        entries = [('quote', ['“{}”'.format(t), '— ' + a]) for t, a in data['quotes']]
        entries += [('word', list(w)) for w in data['words']]
        entries.append(('forecast', extras.forecast(WEATHER, at(8))))
        for kind, lines in entries:
            blocks = render.extra_blocks(kind, lines)
            size, out = render.layout_extra(draw, blocks, x1 - x0, y1 - y0)
            words = sum(len(text.split()) for text, _, _ in blocks)
            self.assertEqual(sum(len(text.split()) for text, _, _ in out), words, lines)
            self.assertGreaterEqual(size, 20, lines)


class RenderExtrasTest(TempStationTest):
    def setUp(self):
        super().setUp()
        self.text = []
        real_text = render.ImageDraw.ImageDraw.text

        def record(draw, xy, text, *args, **kwargs):
            self.text.append(text)
            return real_text(draw, xy, text, *args, **kwargs)

        patcher = mock.patch.object(render.ImageDraw.ImageDraw, 'text', record)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = settings.load()
        self.cfg.update(place_name='Wasilla, Alaska, US')

    def build(self, mode='online', messages=()):
        weather = dict(WEATHER, temp=13, humidity=80, description='Snow', icon='13d',
                       wind_speed=7, wind_deg=0)
        render.build_frame(self.cfg, dict(runtime_state.DEFAULTS, mode=mode), weather, None,
                           list(messages), at(10, 3))
        return self.text

    def test_forecast_fills_an_empty_box(self):
        self.assertIn('30% chance of snow', self.build())

    def test_messages_take_over_the_box(self):
        text = self.build(messages=['Clock not synced'])
        self.assertIn('Clock not synced', text)
        self.assertNotIn('30% chance of snow', text)

    def test_nothing_extra_on_the_hotspot_screen(self):
        self.assertNotIn('30% chance of snow', self.build(mode='hotspot'))


if __name__ == '__main__':
    unittest.main()
