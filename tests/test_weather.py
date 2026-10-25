import copy
import io
import json
from pathlib import Path
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse
from epaper_station import weather, geocode

FIXTURES = Path(__file__).parent / 'fixtures'


class WeatherTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((FIXTURES / 'open_meteo.json').read_text())

    def fetch(self, units='imperial'):
        with mock.patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(self.data).encode())) as call:
            result = weather.fetch_current_and_daily(0, 0, units)
        self.assertEqual(call.call_args.kwargs['timeout'], 15)
        return result, parse_qs(urlparse(call.call_args.args[0]).query)

    def test_request_and_daily(self):
        result, query = self.fetch()
        self.assertEqual(query['timezone'], ['auto'])
        self.assertEqual(query['forecast_days'], ['7'])
        self.assertEqual(query['latitude'], ['0'])
        self.assertEqual(query['longitude'], ['0'])
        self.assertEqual(query['temperature_unit'], ['fahrenheit'])
        self.assertEqual(query['wind_speed_unit'], ['mph'])
        self.assertEqual(result['temp'], 13)
        self.assertEqual(result['daily'][0]['high'], 15)
        self.assertIsNone(result['daily'][1]['sunrise'])
        self.assertIsNone(result['daily'][1]['precipitation_probability'])
        _, query = self.fetch('metric')
        self.assertEqual(query['temperature_unit'], ['celsius'])
        self.assertEqual(query['wind_speed_unit'], ['ms'])

    def test_all_icons_day_and_night(self):
        groups = {'01': [0], '02': [1], '03': [2], '04': [3], '50': [45, 48],
                  '10': [51, 53, 55, 56, 57, 61, 63, 65, 66, 67],
                  '13': [71, 73, 75, 77, 85, 86], '09': [80, 81, 82], '11': [95, 96, 97, 99]}
        for icon, codes in groups.items():
            for code in codes:
                for day, suffix in [(0, 'n'), (1, 'd')]:
                    with self.subTest(code=code, day=day):
                        self.data['current'].update(weather_code=code, is_day=day)
                        self.assertEqual(self.fetch()[0]['icon'], icon + suffix)

    def test_unknown_and_calm(self):
        self.data['current']['weather_code'] = 999
        del self.data['current']['wind_direction_10m']
        result, _ = self.fetch()
        self.assertEqual(result['icon'], '')
        self.assertEqual(result['description'], 'Unknown conditions')
        self.assertIsNone(result['wind_deg'])

    def test_bad_current_and_optional_daily(self):
        original = copy.deepcopy(self.data)
        for field, value in [('temperature_2m', None), ('temperature_2m', float('nan')),
                             ('relative_humidity_2m', 101), ('wind_speed_10m', -1),
                             ('wind_direction_10m', 'north'), ('is_day', None)]:
            self.data = copy.deepcopy(original)
            self.data['current'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.fetch()
        self.data = original
        self.data['daily'] = ['invalid']
        self.assertEqual(self.fetch()[0]['daily'], [])
        self.data = {'error': True}
        with self.assertRaises(ValueError):
            self.fetch()

    def test_timeout_and_coordinates(self):
        with mock.patch('urllib.request.urlopen', side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                weather.fetch_current_and_daily(0, 0, 'metric')
        for lat, lon in [(91, 0), (0, -181), (None, 0), (True, 0)]:
            with self.assertRaises(ValueError):
                weather.fetch_current_and_daily(lat, lon, 'metric')


class GeocodeTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((FIXTURES / 'geocoding.json').read_text())

    def search(self, country=None):
        with mock.patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(self.data).encode())) as call:
            result = geocode.search('Wasilla', country)
        self.assertEqual(call.call_args.kwargs['timeout'], 15)
        return result, parse_qs(urlparse(call.call_args.args[0]).query)

    def test_labels_country_and_zero_coordinates(self):
        results, query = self.search()
        self.assertEqual(results[0]['label'], 'Wasilla, Alaska, US')
        self.assertEqual(results[1]['lat'], 0)
        self.assertEqual(query['count'], ['5'])
        results, query = self.search('US')
        self.assertEqual(len(results), 1)
        self.assertEqual(query['countryCode'], ['US'])

    def test_missing_invalid_and_international(self):
        self.data['results'][0]['name'] = 'München'
        self.data['results'][1]['timezone'] = 'Not/AZone'
        self.data['results'].extend([{}, None, {'name': 'missing coordinates'}])
        self.assertEqual(self.search()[0][0]['label'], 'München, Alaska, US')
        self.assertEqual(len(self.search()[0]), 1)
        self.data = {}
        self.assertEqual(self.search()[0], [])

    def test_migration_disambiguates_zip(self):
        place = dict(name='Wasilla', postcodes=['99654'])
        other = dict(name='Wasilla', postcodes=['12345'])
        with mock.patch.object(geocode, 'search', return_value=[place, other]) as search:
            self.assertEqual(geocode.resolve_legacy('Wasilla', '99654'), place)
            search.assert_called_once_with('Wasilla', 'US')
        with mock.patch.object(geocode, 'search', side_effect=[[other], [place]]) as search:
            self.assertEqual(geocode.resolve_legacy('Wasilla', '99654'), place)
            self.assertEqual(search.call_args.args, ('99654', 'US'))
        with mock.patch.object(geocode, 'search', return_value=[place, other]):
            self.assertIsNone(geocode.resolve_legacy('Wasilla', ''))
        with mock.patch.object(geocode, 'search', return_value=[]):
            self.assertIsNone(geocode.resolve_legacy('Wasilla', '99654'))
