import io
import json
import os
import urllib.request
from unittest import mock

from tests.helpers import TempStationTest
from epaper_station import geocode, netctl, render, settings

GUESS = dict(label='Anchorage, Alaska, US', name='Anchorage', lat=61.2, lon=-149.9,
             timezone='America/Anchorage')
READING = dict(temp=13, humidity=80, description='Snow', icon='13n', wind_speed=7,
               wind_deg=350, units='imperial')
IPAPI = dict(city='Anchorage', region='Alaska', country_code='US', latitude=61.2,
             longitude=-149.9, timezone='America/Anchorage')
IPWHO = dict(success=True, city='Wasilla', region='Alaska', country_code='US', latitude=61.58,
             longitude=-149.44, timezone={'id': 'America/Anchorage'})


class IpLocationServiceTest(TempStationTest):
    def answers(self, *bodies):
        replies = list(bodies)

        def fake(request, timeout=None):
            body = replies.pop(0)
            if isinstance(body, Exception):
                raise body
            return io.BytesIO(json.dumps(body).encode())
        return mock.patch.object(urllib.request, 'urlopen', fake)

    def test_first_service(self):
        with self.answers(IPAPI):
            place = real_ip_location()
        self.assertEqual(place['label'], 'Anchorage, Alaska, US')
        self.assertEqual((place['lat'], place['lon'], place['timezone']),
                         (61.2, -149.9, 'America/Anchorage'))

    def test_falls_back_to_second_service(self):
        limited = dict(error=True, reason='RateLimited')
        with self.answers(limited, IPWHO):
            self.assertEqual(real_ip_location()['label'], 'Wasilla, Alaska, US')
        with self.answers(OSError('offline'), IPWHO):
            self.assertEqual(real_ip_location()['lat'], 61.58)

    def test_nothing_usable(self):
        with self.answers(dict(success=False), dict(latitude=1)):
            self.assertIsNone(real_ip_location())
        with self.answers(dict(IPAPI, timezone='Not/AZone'), OSError()):
            self.assertIsNone(real_ip_location())


# The test helper replaces geocode.ip_location so no test reaches the real services; keep a
# handle on the real one for the tests above.
_real = geocode.ip_location


def real_ip_location():
    return _real()


class IpGuessTest(TempStationTest):
    def setUp(self):
        super().setUp()
        for target, name, value in [(render, 'CACHE_DIR', self.tmp.name + '/cache')]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.lookup = mock.Mock(return_value=GUESS)
        self.tz = mock.Mock()
        def fetch(cfg):
            if cfg['latitude'] is None:
                raise ValueError('Choose your town in Settings.')
            return READING
        self.fetch = mock.Mock(side_effect=fetch)
        for target, name, value in [(geocode, 'ip_location', self.lookup),
                                    (netctl, 'set_timezone', self.tz),
                                    (render, 'fetch_weather', self.fetch)]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_weather_for_the_guessed_place_until_a_town_is_chosen(self):
        cfg = settings.load()
        weather, stale, error = render.get_weather(cfg, True)
        self.assertEqual(weather, READING)
        self.assertEqual(error, render.APPROX_MESSAGE)
        self.assertEqual(cfg['place_name'], 'Anchorage, Alaska, US')
        self.assertEqual(self.fetch.call_args[0][0]['latitude'], 61.2)
        self.tz.assert_called_once_with('America/Anchorage')
        self.assertIsNone(settings.load()['latitude'])  # nothing saved

    def test_lookup_is_cached_for_a_day(self):
        render.get_weather(settings.load(), True)
        render.get_weather(settings.load(), True)
        self.assertEqual(self.lookup.call_count, 1)
        render.ip_guess(settings.load(), True, now=os.path.getmtime(render.ip_location_file())
                        + render.IP_LOCATION_REFRESH + 1)
        self.assertEqual(self.lookup.call_count, 2)

    def test_failed_lookup_waits_an_hour(self):
        self.lookup.return_value = None
        cfg = settings.load()
        weather, stale, error = render.get_weather(cfg, True)
        self.assertIsNone(weather)
        self.assertEqual(error, 'Choose your town in Settings.')
        render.get_weather(settings.load(), True)
        self.assertEqual(self.lookup.call_count, 1)
        self.tz.assert_not_called()

    def test_offline_uses_the_cached_guess_and_does_not_look_up(self):
        render.get_weather(settings.load(), True)
        self.lookup.reset_mock()
        weather, stale, error = render.get_weather(settings.load(), False)
        self.lookup.assert_not_called()
        self.assertEqual(weather, READING)
        self.assertEqual(error, render.APPROX_MESSAGE)

    def test_chosen_town_wins(self):
        cfg = settings.apply_location(dict(label='Wasilla, Alaska, US', lat=61.58, lon=-149.44,
                                           timezone='America/Anchorage'), mock.Mock())
        self.assertEqual(render.get_weather(cfg, True), (READING, None, ''))
        self.lookup.assert_not_called()
        self.assertEqual(self.fetch.call_args[0][0]['latitude'], 61.58)

    def test_existing_time_zone_is_left_alone(self):
        settings.save(timezone='America/New_York')
        render.get_weather(settings.load(), True)
        self.tz.assert_not_called()
