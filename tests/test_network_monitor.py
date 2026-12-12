import unittest

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from epaper_station.network_monitor import NetworkMonitor


class FakeNet(object):
    def __init__(self):
        self.ethernet = False
        self.wifi = False
        self.saved = []
        self.clients = 0
        self.activate_result = True
        self.connect_saved_result = False
        self.hotspot_on = False
        self.calls = []

    def ethernet_connected(self):
        return self.ethernet

    def wifi_connected(self):
        return self.wifi

    def current_ip(self):
        return '192.168.1.50' if (self.ethernet or self.wifi) else ''

    def active_wifi_connection(self):
        return 'Home' if self.wifi else None

    def scan(self):
        self.calls.append('scan')
        return [{'ssid': 'Home', 'signal': 80, 'security': 'WPA2'}]

    def saved_networks(self):
        return self.saved

    def hotspot_clients(self):
        return self.clients

    def start_hotspot(self, ssid, psk):
        self.calls.append(('start_hotspot', ssid, psk))
        self.hotspot_on = True

    def stop_hotspot(self):
        self.calls.append('stop_hotspot')
        self.hotspot_on = False

    def add_network(self, ssid, psk, security, hidden):
        self.calls.append(('add_network', ssid, psk, security, hidden))

    def activate(self, name, timeout):
        self.calls.append(('activate', name))
        self.wifi = self.activate_result
        return self.activate_result

    def connect_saved(self, timeout):
        self.calls.append('connect_saved')
        self.wifi = self.connect_saved_result
        return self.connect_saved_result


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.net = FakeNet()
        self.state = {}
        self.renders = 0
        self.monitor = NetworkMonitor(self.net, lambda: {'hotspot_ssid': 'WS-1A2B', 'hotspot_psk': 'pw12345678'},
                                      self.state.update, self.render, clock=lambda: self.now,
                                      wall_clock=lambda: 1000000.0 + self.now)

    def render(self):
        self.renders += 1

    def advance(self, seconds):
        self.now += seconds
        self.monitor.step()

    def start_in_hotspot(self):
        self.advance(NetworkMonitor.BOOT_GRACE)
        self.assertEqual(self.monitor.mode, 'hotspot')
        self.net.calls.clear()

    def test_boot_with_network_goes_online(self):
        self.net.ethernet = True
        self.advance(1)
        self.assertEqual(self.state['mode'], 'online')
        self.assertEqual(self.state['ip'], '192.168.1.50')
        self.assertEqual(self.renders, 1)

    def test_boot_grace_then_hotspot(self):
        self.advance(NetworkMonitor.BOOT_GRACE - 1)
        self.assertEqual(self.monitor.mode, 'starting')
        self.advance(1)
        self.assertEqual(self.state['mode'], 'hotspot')
        # Scan happens before the radio becomes a hotspot
        self.assertEqual(self.net.calls, ['scan', ('start_hotspot', 'WS-1A2B', 'pw12345678')])
        self.assertEqual(self.state['scan_results'][0]['ssid'], 'Home')
        self.assertEqual(self.state['message'], 'No network found')

    def test_network_lost_waits_before_hotspot(self):
        self.net.wifi = True
        self.advance(1)
        self.net.wifi = False
        self.advance(10)
        self.assertEqual(self.state['mode'], 'offline')
        self.advance(NetworkMonitor.OFFLINE_BEFORE_HOTSPOT - 1)
        self.assertEqual(self.monitor.mode, 'offline')
        self.advance(1)
        self.assertEqual(self.state['mode'], 'hotspot')

    def test_network_back_before_hotspot(self):
        self.net.wifi = True
        self.advance(1)
        self.net.wifi = False
        self.advance(10)
        self.net.wifi = True
        self.advance(10)
        self.assertEqual(self.state['mode'], 'online')

    def test_ethernet_plugged_in_stops_hotspot(self):
        self.start_in_hotspot()
        self.net.ethernet = True
        self.advance(10)
        self.assertEqual(self.state['mode'], 'online')
        self.assertIn('stop_hotspot', self.net.calls)

    def test_retry_joins_saved_network(self):
        self.start_in_hotspot()
        self.net.saved = [{'name': 'Home'}]
        self.net.connect_saved_result = True
        self.advance(NetworkMonitor.HOTSPOT_RETRY - 1)
        self.assertEqual(self.net.calls, [])
        self.advance(1)
        self.assertEqual(self.net.calls, ['stop_hotspot', 'connect_saved'])
        self.assertEqual(self.state['mode'], 'online')

    def test_retry_failure_restarts_hotspot(self):
        self.start_in_hotspot()
        self.net.saved = [{'name': 'Home'}]
        self.advance(NetworkMonitor.HOTSPOT_RETRY)
        self.assertEqual(self.net.calls[:3], ['stop_hotspot', 'connect_saved', 'scan'])
        self.assertTrue(self.net.hotspot_on)
        self.assertEqual(self.state['mode'], 'hotspot')

    def test_retry_skipped_without_saved_networks(self):
        self.start_in_hotspot()
        self.advance(NetworkMonitor.HOTSPOT_RETRY)
        self.assertNotIn('connect_saved', self.net.calls)
        self.assertTrue(self.net.hotspot_on)

    def test_retry_skipped_while_client_connected(self):
        self.start_in_hotspot()
        self.net.saved = [{'name': 'Home'}]
        self.net.clients = 1
        self.advance(NetworkMonitor.HOTSPOT_RETRY)
        self.assertEqual(self.net.calls, [])
        self.net.clients = 0
        self.advance(NetworkMonitor.HOTSPOT_RETRY)
        self.assertIn('connect_saved', self.net.calls)

    def test_connect_success(self):
        self.start_in_hotspot()
        renders = self.renders
        self.monitor.connect('Home', 'password1', 'wpa-psk', False)
        self.advance(1)
        self.assertEqual(self.net.calls, [('add_network', 'Home', 'password1', 'wpa-psk', False),
                                          'stop_hotspot', ('activate', 'Home')])
        self.assertEqual(self.state['mode'], 'online')
        self.assertEqual(self.state['message'], 'Connected to Home 192.168.1.50')
        self.assertEqual(self.state['last_connect'], {'ssid': 'Home', 'ok': True, 'reason': '',
                                                      'time': 1000000.0 + self.now})
        self.assertEqual(self.renders, renders + 2)  # connecting, then online
        self.advance(NetworkMonitor.CONNECTED_TTL)
        self.assertEqual(self.state['message'], '')

    def test_connect_failure_restarts_hotspot(self):
        self.start_in_hotspot()
        self.net.activate_result = False
        self.monitor.connect('Home', 'wrongpass', 'wpa-psk', False)
        self.advance(1)
        self.assertEqual(self.state['mode'], 'hotspot')
        self.assertTrue(self.net.hotspot_on)
        self.assertTrue(self.state['message'].startswith('Could not join Home'))
        self.assertEqual((self.state['last_connect']['ssid'], self.state['last_connect']['ok'],
                          self.state['last_connect']['reason']), ('Home', False, 'join'))

    def test_connect_error_part_way_does_not_get_stuck(self):
        self.start_in_hotspot()

        def broken_stop():
            raise RuntimeError('nmcli crashed')
        self.net.stop_hotspot = broken_stop
        self.monitor.connect('Home', 'password1', 'wpa-psk', False)
        self.advance(1)
        self.assertEqual(self.monitor.mode, 'connecting')
        self.net.stop_hotspot = lambda: None
        self.advance(10)
        self.assertEqual(self.monitor.mode, 'hotspot')
        self.assertEqual(self.state['last_connect']['reason'], 'error')
        self.assertEqual(self.state['last_connect']['ssid'], 'Home')

    def test_connect_save_failure_is_recorded(self):
        self.start_in_hotspot()

        def broken_add(*args):
            raise ValueError('bad name')
        self.net.add_network = broken_add
        self.monitor.connect('Home', 'password1', 'wpa-psk', False)
        self.advance(1)
        self.assertEqual(self.state['last_connect']['reason'], 'save')
        self.assertTrue(self.net.hotspot_on)

    def test_force_hotspot_times_out_after_idle(self):
        self.net.ethernet = True
        self.advance(1)
        self.monitor.force_hotspot()
        self.advance(1)
        self.assertEqual(self.state['mode'], 'hotspot')
        self.assertTrue(self.state['forced'])
        self.assertEqual(self.state['ip'], '192.168.1.50')  # still reachable on the LAN
        # Ethernet being up does not end a forced hotspot, and web activity keeps it alive
        self.advance(NetworkMonitor.FORCED_HOTSPOT_IDLE - 100)
        self.monitor.touch()
        self.advance(NetworkMonitor.FORCED_HOTSPOT_IDLE - 1)
        self.assertEqual(self.monitor.mode, 'hotspot')
        self.advance(1)
        self.assertEqual(self.state['mode'], 'online')
        self.assertFalse(self.net.hotspot_on)

    def test_rescan_in_hotspot_cycles_ap(self):
        self.start_in_hotspot()
        self.monitor.rescan()
        self.advance(1)
        self.assertEqual(self.net.calls[:3], ['stop_hotspot', 'scan', ('start_hotspot', 'WS-1A2B', 'pw12345678')])

    def test_rescan_while_online_keeps_connection(self):
        self.net.wifi = True
        self.advance(1)
        self.monitor.rescan()
        self.advance(1)
        self.assertEqual(self.net.calls, ['scan'])

    def test_message_expires(self):
        self.start_in_hotspot()
        self.advance(NetworkMonitor.MESSAGE_TTL)
        self.assertEqual(self.state['message'], '')

    def test_button_message_is_drawn_and_expires(self):
        self.advance(1)
        renders = self.renders
        self.monitor.show_message('IP 10.0.1.126 on Home', 60)
        self.monitor.step()
        self.assertEqual(self.state['message'], 'IP 10.0.1.126 on Home')
        self.assertEqual(self.renders, renders + 1)
        self.advance(60)
        self.assertEqual(self.state['message'], '')

    def test_hotspot_start_failure_retries_later(self):
        def broken_start(ssid, psk):
            raise RuntimeError('wifi blocked')
        self.net.start_hotspot = broken_start
        self.advance(NetworkMonitor.BOOT_GRACE)
        self.assertEqual(self.state['mode'], 'offline')
        self.assertIn('wifi blocked', self.state['message'])


if __name__ == '__main__':
    unittest.main()
