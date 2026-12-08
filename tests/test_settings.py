import json
import os
import stat
import unittest

from tests.helpers import TempStationTest
from epaper_station import settings


class SettingsTest(TempStationTest):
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

    def test_button_defaults_to_gpio_27(self):
        self.assertEqual(settings.load()['button_gpio'], 27)

    def test_button_moves_off_the_display_reset_pin(self):
        # GPIO 17 was the button's pin before the 7.5" display, whose RST now uses it
        with open(settings.CONFIG_FILE, 'w') as out_file:
            json.dump({'button_gpio': 17}, out_file)
        self.assertEqual(settings.load()['button_gpio'], 27)
        with open(settings.CONFIG_FILE) as in_file:
            self.assertEqual(json.load(in_file)['button_gpio'], 27)  # saved, not just reported

    def test_button_on_any_reserved_pin_is_moved(self):
        for pin in (2, 3, 8, 10, 11, 18, 24, 25):
            with open(settings.CONFIG_FILE, 'w') as out_file:
                json.dump({'button_gpio': pin}, out_file)
            self.assertEqual(settings.load()['button_gpio'], 27, pin)

    def test_other_custom_button_pin_is_kept(self):
        with open(settings.CONFIG_FILE, 'w') as out_file:
            json.dump({'button_gpio': 22}, out_file)
        self.assertEqual(settings.load()['button_gpio'], 22)

    def test_save_rejects_unknown_keys(self):
        settings.save(units='metric')
        self.assertEqual(settings.load()['units'], 'metric')
        with self.assertRaises(KeyError):
            settings.save(colour='blue')


if __name__ == '__main__':
    unittest.main()
