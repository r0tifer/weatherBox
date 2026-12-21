import os
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from epaper_station import netctl


class FakeRun(object):
    # Answers nmcli/iw calls from a table of argv-prefix -> stdout, and records every argv
    def __init__(self, answers=None):
        self.answers = answers or {}
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        for prefix, (code, stdout) in self.answers.items():
            if tuple(args[:len(prefix)]) == prefix:
                return subprocess.CompletedProcess(args, code, stdout, '')
        return subprocess.CompletedProcess(args, 0, '', '')


DEVICES = 'wlan0:wifi:connected\neth0:ethernet:unavailable\nlo:loopback:connected (externally)\n'


class ParsingTest(unittest.TestCase):
    def test_split_terse_handles_escapes(self):
        self.assertEqual(netctl.split_terse(r'My\:Net:80:WPA2'), ['My:Net', '80', 'WPA2'])
        self.assertEqual(netctl.split_terse(r'back\\slash::'), ['back\\slash', '', ''])

    def test_scan_dedupes_and_sorts(self):
        fake = FakeRun({('nmcli', '-t', '-f', 'SSID,SIGNAL,SECURITY'): (0,
            'Home:40:WPA2\nHome:80:WPA2\n:90:WPA2\nCafe:60:\nOffice\\:5G:70:WPA2 802.1X\n')})
        with mock.patch.object(netctl.subprocess, 'run', fake):
            networks = netctl.scan()
        self.assertEqual([(n['ssid'], n['signal']) for n in networks],
                         [('Home', 80), ('Office:5G', 70), ('Cafe', 60)])

    def test_security_from_scan(self):
        self.assertEqual(netctl.security_from_scan(''), 'none')
        self.assertEqual(netctl.security_from_scan('--'), 'none')
        self.assertEqual(netctl.security_from_scan('WPA1 WPA2'), 'wpa-psk')
        self.assertEqual(netctl.security_from_scan('WPA2 WPA3'), 'wpa-psk')
        self.assertEqual(netctl.security_from_scan('WPA3'), 'sae')
        self.assertIsNone(netctl.security_from_scan('WPA2 802.1X'))

    def test_status_checks(self):
        fake = FakeRun({
            ('nmcli', '-t', '-f', 'DEVICE,TYPE,STATE'): (0, DEVICES),
            ('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show', '--active'):
                (0, 'Home:802-11-wireless\nlo:loopback\n'),
            ('nmcli', '-g', 'IP4.ADDRESS'): (0, '192.168.1.50/24 | 10.0.0.2/8\n'),
        })
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertFalse(netctl.ethernet_connected())
            self.assertTrue(netctl.wifi_connected())
            self.assertEqual(netctl.current_ip(), '192.168.1.50')

    def test_hotspot_is_not_wifi_connected(self):
        fake = FakeRun({('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show', '--active'):
                        (0, 'epaper-hotspot:802-11-wireless\n')})
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertFalse(netctl.wifi_connected())

    def test_saved_networks_excludes_hotspot(self):
        fake = FakeRun({('nmcli', '-t', '-f', 'NAME,TYPE,AUTOCONNECT-PRIORITY,ACTIVE'): (0,
            'Cabin:802-11-wireless:0:no\nHome:802-11-wireless:20:yes\n'
            'epaper-hotspot:802-11-wireless:0:no\nWired:802-3-ethernet:0:yes\n')})
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertEqual(netctl.saved_networks(), [
                {'name': 'Home', 'priority': 20, 'active': True},
                {'name': 'Cabin', 'priority': 0, 'active': False}])


class ConnectSavedTest(unittest.TestCase):
    SAVED = ('nmcli', '-t', '-f', 'NAME,TYPE,AUTOCONNECT-PRIORITY,ACTIVE')
    SCAN = ('nmcli', '-t', '-f', 'SSID,SIGNAL,SECURITY')
    ACTIVE = ('nmcli', '-t', '-f', 'NAME,TYPE', 'connection', 'show', '--active')

    def fake(self, scan, up_ok, active):
        answers = {
            self.SAVED: (0, 'Cabin:802-11-wireless:10:no\nHome:802-11-wireless:0:no\n'
                            'epaper-hotspot:802-11-wireless:0:no\n'),
            self.SCAN: (0, scan),
            self.ACTIVE: (0, active),
        }
        for name, ssid in (('Cabin', 'CabinNet'), ('Home', 'RobotHome')):
            answers[('nmcli', '-t', '-f', '802-11-wireless.ssid,802-11-wireless.hidden',
                     'connection', 'show', 'id', name)] = (
                0, '802-11-wireless.ssid:{}\n802-11-wireless.hidden:no\n'.format(ssid))
        for name in ('Cabin', 'Home'):
            answers[('nmcli', '--wait', '45', 'connection', 'up', 'id', name)] = (
                0 if name in up_ok else 4, '')
        return FakeRun(answers)

    def ups(self, fake):
        return [c[-1] for c in fake.calls if c[3:5] == ['connection', 'up']]

    def test_joins_saved_network_in_range_by_name(self):
        fake = self.fake('RobotHome:60:WPA2\n', {'Home'}, 'Home:802-11-wireless\n')
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertTrue(netctl.connect_saved())
        self.assertEqual(self.ups(fake), ['Home'])  # Cabin is out of range
        self.assertFalse(any(c[1:3] == ['device', 'connect'] or c[3:5] == ['device', 'connect']
                             for c in fake.calls))
        self.assertNotIn('epaper-hotspot', self.ups(fake))

    def test_nothing_in_range(self):
        fake = self.fake('Neighbour:60:WPA2\n', set(), '')
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertFalse(netctl.connect_saved())
        self.assertEqual(self.ups(fake), [])

    def test_empty_scan_tries_every_saved_network(self):
        fake = self.fake('', set(), '')
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertFalse(netctl.connect_saved())
        self.assertEqual(self.ups(fake), ['Cabin', 'Home'])

    def test_hotspot_coming_up_is_not_success(self):
        fake = self.fake('RobotHome:60:WPA2\n', {'Home'}, 'epaper-hotspot:802-11-wireless\n')
        with mock.patch.object(netctl.subprocess, 'run', fake):
            self.assertFalse(netctl.connect_saved())


class ValidationTest(unittest.TestCase):
    def test_rejects_bad_input(self):
        for ssid, psk, security in [('', 'password1', 'wpa-psk'), ('x' * 33, 'password1', 'wpa-psk'),
                                    ('Home', 'short', 'wpa-psk'), ('Home', 'p' * 64, 'sae'),
                                    ('Home', 'pass\nword', 'wpa-psk'), ('Home', 'password1', 'wep'),
                                    ('epaper-hotspot', 'password1', 'wpa-psk')]:
            with self.assertRaises(ValueError, msg=(ssid, psk, security)):
                netctl.validate_network(ssid, psk, security)

    def test_accepts_valid_input(self):
        netctl.validate_network('Home', 'password1', 'wpa-psk')
        netctl.validate_network('Home', 'a1' * 32, 'wpa-psk')  # 64-digit hex key
        netctl.validate_network('Cafe', '', 'none')


class KeyfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(netctl, 'CONNECTIONS_DIR', self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.fake = FakeRun({('nmcli', '-t', '-f', 'DEVICE,TYPE,STATE'): (0, DEVICES)})
        patcher = mock.patch.object(netctl.subprocess, 'run', self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def keyfile(self):
        files = os.listdir(self.tmp.name)
        self.assertEqual(len(files), 1)
        path = os.path.join(self.tmp.name, files[0])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as in_file:
            return in_file.read()

    def assert_psk_not_in_argv(self, psk):
        for call in self.fake.calls:
            self.assertFalse(any(psk in arg for arg in call), call)

    def test_wpa2_network(self):
        netctl.add_network('Home Net', ' secret\\pass', 'wpa-psk', priority=10)
        text = self.keyfile()
        self.assertIn('id=Home Net\n', text)
        self.assertIn('ssid=72;111;109;101;32;78;101;116;\n', text)
        self.assertIn('key-mgmt=wpa-psk\n', text)
        self.assertIn('psk=\\ssecret\\\\pass\n', text)  # leading space and backslash escaped
        self.assertIn('autoconnect-priority=10\n', text)
        self.assertNotIn('hidden', text)
        self.assert_psk_not_in_argv('secret')
        self.assertIn(['nmcli', 'connection', 'delete', 'id', 'Home Net'], self.fake.calls)
        self.assertEqual(self.fake.calls[-1][:3], ['nmcli', 'connection', 'load'])

    def test_keyfile_is_synced_to_disk(self):
        with mock.patch.object(netctl.os, 'fsync', wraps=os.fsync) as fsync:
            netctl.add_network('Home Net', 'password123', 'wpa-psk')
        fsync.assert_called()

    def test_wpa3_hidden_network(self):
        netctl.add_network('Hidden', 'password123', 'sae', hidden=True)
        text = self.keyfile()
        self.assertIn('key-mgmt=sae\n', text)
        self.assertIn('hidden=true\n', text)
        self.assert_psk_not_in_argv('password123')

    def test_open_network_has_no_security_section(self):
        netctl.add_network('Cafe', '', 'none')
        self.assertNotIn('[wifi-security]', self.keyfile())

    def test_hotspot(self):
        netctl.start_hotspot('WeatherStation-1A2B', 'abcdefgh23')
        text = self.keyfile()
        for line in ('id=epaper-hotspot', 'interface-name=wlan0', 'autoconnect=false', 'mode=ap',
                     'band=bg', 'pmf=1', 'proto=rsn', 'method=shared', 'address1=10.42.0.1/24',
                     'psk=abcdefgh23'):
            self.assertIn(line + '\n', text)
        self.assert_psk_not_in_argv('abcdefgh23')
        self.assertEqual(self.fake.calls[-1],
                         ['nmcli', '--wait', '30', 'connection', 'up', 'id', 'epaper-hotspot'])

    def test_failed_command_raises(self):
        self.fake.answers[('nmcli', 'connection', 'delete', 'id', 'Gone')] = (10, '')
        with self.assertRaises(netctl.NetError):
            netctl.delete_network('Gone')
        with self.assertRaises(ValueError):
            netctl.delete_network('epaper-hotspot')


if __name__ == '__main__':
    unittest.main()
