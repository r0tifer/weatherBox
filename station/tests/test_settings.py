import json
import os
import stat
import unittest
from unittest import mock

from tests.helpers import TempStationTest
from epaper_station import settings


class SettingsTest(TempStationTest):
    def test_save_syncs_file_and_folder(self):
        with mock.patch.object(settings.os, 'fsync', wraps=os.fsync) as fsync:
            settings.save(units='metric')
        self.assertGreaterEqual(fsync.call_count, 2)  # the file, then its folder
        self.assertEqual(settings.load()['units'], 'metric')

    def test_first_load_generates_secrets(self):
        cfg = settings.load()
        self.assertEqual(cfg['hotspot_ssid'], 'WeatherStation-1A2B')
        self.assertEqual(len(cfg['hotspot_psk']), 10)
        self.assertTrue(set(cfg['hotspot_psk']) <= set(settings.PSK_ALPHABET))
        self.assertEqual(stat.S_IMODE(os.stat(settings.CONFIG_FILE).st_mode), 0o600)
        self.assertEqual(settings.load(), cfg)  # stable across loads

    def test_migrates_old_files(self):
        with open(settings.CONFIG_FILE, 'w') as out_file:
            json.dump({'owm_api_key': 'abc'}, out_file)
        with open(settings.LEGACY_GEO_FILE, 'w') as out_file:
            json.dump({'zip': '99654', 'city': 'Wasilla'}, out_file)
        cfg = settings.load()
        self.assertNotIn('owm_api_key', cfg)
        self.assertEqual((cfg['zip'], cfg['city'], cfg['location_migration']),
                         ('99654', 'Wasilla', 'pending'))
        self.assertEqual(settings.load(), cfg)

    def test_legacy_file_does_not_override_config_city(self):
        with open(settings.CONFIG_FILE, 'w') as out_file:
            json.dump({'city': 'Paris'}, out_file)
        with open(settings.LEGACY_GEO_FILE, 'w') as out_file:
            json.dump({'zip': '99654', 'city': 'Wasilla'}, out_file)
        cfg = settings.load()
        self.assertEqual(cfg['city'], 'Paris')
        self.assertNotIn('zip', cfg)

    def test_button_moves_off_the_display_reset_pin(self):
        with open(settings.CONFIG_FILE, 'w') as out_file:
            json.dump({'button_gpio': 17}, out_file)
        self.assertEqual(settings.load()['button_gpio'], 27)
        settings.save(button_gpio=22)  # any other custom pin is kept
        self.assertEqual(settings.load()['button_gpio'], 22)

    def test_display_defaults(self):
        cfg = settings.load()
        self.assertEqual((cfg['button_gpio'], cfg['partial_refresh'], cfg['full_refresh_minutes'],
                          cfg['rotate_180']), (27, True, 60, False))

    def test_save_rejects_unknown_keys(self):
        settings.save(units='metric')
        self.assertEqual(settings.load()['units'], 'metric')
        with self.assertRaises(KeyError):
            settings.save(colour='blue')


if __name__ == '__main__':
    unittest.main()
