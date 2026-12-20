import os
import unittest
from unittest import mock

from tests.helpers import TempStationTest
from epaper_station import buttons, netctl, runtime_state, settings, station_actions
from epaper_station.station_actions import StationActions


class FakeActions(object):
    def __init__(self):
        self.calls = []

    def network_summary(self):
        return 'IP 10.0.1.126 on Home (weatherstation.local)'

    def shutdown(self):
        self.calls.append('shutdown')

    def factory_reset(self):
        self.calls.append('factory_reset')


class GestureTest(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.messages = []
        self.hotspots = []
        self.actions = FakeActions()
        self.g = buttons.Gestures(lambda text, ttl: self.messages.append(text),
                                  lambda: self.hotspots.append(1), self.actions,
                                  clock=lambda: self.now)

    def hold(self, seconds):
        # Press, get a held() call every second like gpiozero's hold_repeat, then release
        self.g.pressed()
        for _ in range(int(seconds)):
            self.now += 1
            self.g.held()
        self.now += seconds - int(seconds)
        self.g.released()

    def wait(self, seconds):
        for _ in range(int(seconds)):
            self.now += 1
            self.g.tick()

    def test_short_press_shows_the_address(self):
        self.hold(0.3)
        self.assertEqual(self.messages, ['IP 10.0.1.126 on Home (weatherstation.local)'])
        self.assertEqual(self.hotspots, [])
        self.assertEqual(self.actions.calls, [])

    def test_releasing_before_five_seconds_is_a_short_press(self):
        self.hold(4.5)
        self.assertEqual(self.messages, ['IP 10.0.1.126 on Home (weatherstation.local)'])

    def test_five_seconds_starts_the_hotspot(self):
        self.hold(6)
        self.assertEqual(self.messages, ['Release now for WiFi setup'])
        self.assertEqual(self.hotspots, [1])
        self.assertEqual(self.actions.calls, [])

    def test_ten_seconds_shuts_down(self):
        self.hold(12)
        self.assertEqual(self.messages, ['Release now for WiFi setup', 'Release now to shut down'])
        self.assertEqual(self.actions.calls, ['shutdown'])
        self.assertEqual(self.hotspots, [])

    def test_fifteen_seconds_still_shuts_down(self):
        self.hold(17)
        self.assertEqual(self.actions.calls, ['shutdown'])

    def test_reset_needs_a_second_press(self):
        self.hold(21)
        self.assertEqual(self.messages[-2:], ['Release now to reset to factory settings',
                                              buttons.CONFIRM_PROMPT])
        self.assertEqual(self.actions.calls, [])
        self.wait(5)
        self.hold(0.2)
        self.assertEqual(self.actions.calls, ['factory_reset'])

    def test_reset_is_cancelled_without_a_second_press(self):
        self.hold(25)
        self.wait(buttons.CONFIRM_WINDOW + 1)
        self.assertEqual(self.messages[-1], buttons.CANCELLED)
        self.assertEqual(self.actions.calls, [])
        self.hold(0.2)  # a later press is an ordinary short press again
        self.assertEqual(self.actions.calls, [])
        self.assertEqual(self.messages[-1], 'IP 10.0.1.126 on Home (weatherstation.local)')

    def test_long_hold_after_reset_prompt_cancels(self):
        self.hold(21)
        self.wait(2)
        self.hold(6)
        self.assertEqual(self.actions.calls, [])
        self.assertEqual(self.hotspots, [])
        self.assertEqual(self.messages[-1], buttons.CANCELLED)

    def test_bounce_right_after_reset_hold_is_ignored(self):
        self.hold(21)
        self.now += 0.05
        self.g.released()          # stray release with no press: ignored
        self.g.pressed()
        self.now += 0.05
        self.g.released()          # bounce within CONFIRM_IGNORE
        self.assertEqual(self.actions.calls, [])
        self.wait(3)
        self.hold(0.2)
        self.assertEqual(self.actions.calls, ['factory_reset'])

    def test_reserved_pin_disables_button(self):
        with self.assertLogs('epaper_station.buttons', 'WARNING'):
            self.assertIsNone(buttons.start_button(self.g, 17, None))


class FakeNet(object):
    def __init__(self, ip='10.0.1.126', ssid='Home'):
        self.ip, self.ssid, self.calls = ip, ssid, []

    def current_ip(self):
        return self.ip

    def active_wifi_connection(self):
        return self.ssid

    def hostname(self):
        return 'weatherstation'

    def forget_all_networks(self):
        self.calls.append('forget')

    def shutdown(self):
        self.calls.append('shutdown')

    def reboot(self):
        self.calls.append('reboot')


class StationActionsTest(TempStationTest):
    def setUp(self):
        super().setUp()
        self.net = FakeNet()
        self.notices = []
        self.cache = self.tmp.name + '/cache'
        os.makedirs(self.cache)
        self.actions = StationActions(self.net, render=lambda: self.notices.append(
            runtime_state.read()['notice']), cache_dir=self.cache)

    def test_network_summary(self):
        runtime_state.update(mode='online')
        self.assertEqual(self.actions.network_summary(), 'IP 10.0.1.126 on Home (weatherstation.local)')
        self.net.ssid = None
        self.assertEqual(self.actions.network_summary(), 'IP 10.0.1.126 by cable (weatherstation.local)')
        self.net.ip = ''
        self.assertEqual(self.actions.network_summary(), 'No network connection')
        runtime_state.update(mode='hotspot')
        self.assertEqual(self.actions.network_summary(),
                         'WiFi setup is on. Join ' + settings.load()['hotspot_ssid'])

    def test_shutdown_draws_the_notice_first(self):
        self.actions.shutdown()
        self.assertEqual(self.notices, ['shutdown'])
        self.assertEqual(self.net.calls, ['shutdown'])

    def test_factory_reset(self):
        before = settings.save(place_name='Wasilla, Alaska, US', latitude=61.58, longitude=-149.44,
                               timezone='America/Anchorage', units='metric', rotate_180=True,
                               admin_password_hash='hash')
        for name in ('last_weather.json', 'history.json', 'keep.json'):
            open(os.path.join(self.cache, name), 'w').close()
        self.actions.factory_reset()
        self.assertEqual(self.notices, ['reset'])
        self.assertEqual(self.net.calls, ['forget', 'reboot'])
        after = settings.load()
        for key in ('place_name', 'latitude', 'timezone', 'units', 'admin_password_hash'):
            self.assertEqual(after[key], settings.DEFAULTS[key], key)
        for key in ('hotspot_ssid', 'hotspot_psk', 'secret_key', 'rotate_180'):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(sorted(os.listdir(self.cache)), ['keep.json'])

    def test_get_ready_to_gift(self):
        settings.save(place_name='Wasilla, Alaska, US', latitude=61.58, rotate_180=True)
        open(os.path.join(self.cache, 'last_weather.json'), 'w').close()
        self.actions.get_ready_to_gift('  Merry Christmas, Dad!  ')
        # Resets like a factory reset, then draws the welcome screen and powers off
        self.assertEqual(self.notices, ['welcome'])
        self.assertEqual(runtime_state.read()['gift_note'], 'Merry Christmas, Dad!')
        self.assertEqual(self.net.calls, ['forget', 'shutdown'])
        self.assertIsNone(settings.load()['latitude'])
        self.assertTrue(settings.load()['rotate_180'])
        self.assertEqual(os.listdir(self.cache), [])

    def test_gift_note_is_cut_to_one_line(self):
        self.actions.get_ready_to_gift('x' * 200 + '\nsecond line')
        self.assertEqual(runtime_state.read()['gift_note'], 'x' * station_actions.GIFT_NOTE_MAX)


class ForgetNetworksTest(unittest.TestCase):
    def test_forget_all_networks_keeps_the_hotspot(self):
        deleted = []
        with mock.patch.object(netctl, 'saved_networks', return_value=[{'name': 'Home'}, {'name': 'Cabin'}]), \
                mock.patch.object(netctl, '_nmcli', lambda *a, **k: deleted.append(a[-1])):
            netctl.forget_all_networks()
        self.assertEqual(deleted, ['Home', 'Cabin'])


if __name__ == '__main__':
    unittest.main()
