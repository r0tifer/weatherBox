import json
import os
import subprocess
import sys
from unittest import mock
from tests.helpers import TempStationTest
from epaper_station import geocode, netctl, settings, render

PLACE = dict(label='Wasilla, Alaska, US', lat=61.58, lon=-149.44, timezone='America/Anchorage')
READING = dict(temp=13, humidity=80, description='Snow', icon='13n', wind_speed=7,
               wind_deg=350, units='imperial')


class LocationTest(TempStationTest):
    def setUp(self):
        super().setUp()
        with open(settings.CONFIG_FILE, 'w') as out:
            json.dump(dict(city='Wasilla', zip='99654', owm_api_key='secret'), out)
        self.cfg = settings.load()
        self.patch = mock.patch.object(render, 'CACHE_DIR', self.tmp.name)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        with open(render.cache_file(), 'w') as out:
            json.dump(dict(weather=READING, fetched=123), out)

    def test_migration_and_legacy_cache_survive_provider_failure(self):
        with mock.patch.object(geocode, 'resolve_legacy', return_value=PLACE), \
                mock.patch.object(netctl, 'set_timezone') as tz, \
                mock.patch.object(render, 'fetch_weather', side_effect=OSError):
            weather, age, _ = render.get_weather(self.cfg, True)
        tz.assert_called_once_with('America/Anchorage')
        self.assertEqual(weather, READING)
        self.assertEqual(age, 123)
        cfg = settings.load()
        self.assertEqual(cfg['latitude'], PLACE['lat'])
        self.assertNotIn('city', cfg)
        self.assertEqual(cfg['hotspot_psk'], self.cfg['hotspot_psk'])
        self.assertEqual(render.load_cache(cfg), (READING, 123))

    def test_offline_transient_and_ambiguous(self):
        with mock.patch.object(geocode, 'resolve_legacy', side_effect=OSError) as lookup:
            self.assertEqual(render.get_weather(self.cfg, False)[0], READING)
            lookup.assert_not_called()
            self.assertEqual(render.get_weather(self.cfg, True)[0], READING)
        self.assertEqual(settings.load()['location_migration'], 'pending')
        with mock.patch.object(geocode, 'resolve_legacy', return_value=None) as lookup:
            self.assertEqual(render.get_weather(self.cfg, True)[0], READING)
            render.get_weather(self.cfg, True)
            lookup.assert_called_once()
        self.assertEqual(settings.load()['location_migration'], 'selection_required')

    def test_timezone_failure(self):
        before = settings.load()
        with mock.patch.object(netctl, 'set_timezone', side_effect=netctl.NetError('failure')):
            with self.assertRaises(netctl.NetError):
                settings.apply_location(PLACE, netctl)
        self.assertEqual(settings.load(), before)

    def test_owner_selection_wins_over_pending_migration(self):
        other = dict(PLACE, label='Other town', lat=0, lon=0, timezone='UTC')
        net = mock.Mock()
        settings.apply_location(other, net)
        settings.apply_location(PLACE, net, expected=self.cfg)
        self.assertEqual(settings.load()['latitude'], 0)
        net.set_timezone.assert_called_once_with('UTC')
        self.assertEqual(render.load_cache(settings.load()), (None, None))

    def test_cache_units_and_location(self):
        net = mock.Mock()
        cfg = settings.apply_location(PLACE, net)
        render.save_cache(READING, cfg)
        self.assertEqual(render.load_cache(cfg)[0], READING)
        self.assertEqual(render.load_cache(dict(cfg, units='metric')), (None, None))
        self.assertEqual(render.load_cache(dict(cfg, latitude=0)), (None, None))

    def test_cache_write_failure_keeps_live_data(self):
        cfg = settings.apply_location(PLACE, mock.Mock())
        with mock.patch.object(render, 'fetch_weather', return_value=READING), \
                mock.patch.object(render, 'save_cache', side_effect=OSError):
            self.assertEqual(render.get_weather(cfg, True), (READING, None, ''))

    def test_migration_race_does_not_relabel_old_cache(self):
        other = dict(PLACE, label='Other town', lat=0, lon=0, timezone='UTC')
        def lookup(*args):
            settings.apply_location(other, mock.Mock())
            return PLACE
        with mock.patch.object(geocode, 'resolve_legacy', side_effect=lookup), \
                mock.patch.object(render, 'fetch_weather', side_effect=OSError):
            self.assertIsNone(render.get_weather(self.cfg, True)[0])
        self.assertEqual(settings.load()['latitude'], 0)
        self.assertEqual(render.load_cache(settings.load()), (None, None))

    def test_process_save_waits_for_location_transaction(self):
        code = ('import sys; from epaper_station import settings; '
                'settings.CONFIG_FILE=sys.argv[1]; '
                'print("ready", flush=True); settings.save(units="metric")')
        with settings.transaction():
            process = subprocess.Popen([sys.executable, '-c', code, settings.CONFIG_FILE],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(process.stdout.readline().strip(), 'ready')
            with self.assertRaises(subprocess.TimeoutExpired):
                process.wait(timeout=0.1)
        _, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0, stderr)
        self.assertEqual(settings.load()['units'], 'metric')
