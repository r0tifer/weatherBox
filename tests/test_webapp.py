import re
import time
import unittest
from unittest import mock

from tests.helpers import TempStationTest
from werkzeug.security import generate_password_hash
from epaper_station import netctl, runtime_state, settings, webapp

HOTSPOT_CLIENT = {'REMOTE_ADDR': '10.42.0.23'}
LAN_CLIENT = {'REMOTE_ADDR': '192.168.1.20'}


class FakeMonitor(object):
    def __init__(self):
        self.calls = []

    def connect(self, *args):
        self.calls.append(('connect',) + args)

    def force_hotspot(self):
        self.calls.append(('force_hotspot',))

    def rescan(self):
        self.calls.append(('rescan',))

    def touch(self):
        pass


class FakeNet(object):
    SECURITY_TYPES = netctl.SECURITY_TYPES
    validate_network = staticmethod(netctl.validate_network)
    security_from_scan = staticmethod(netctl.security_from_scan)

    def __init__(self):
        self.calls = []
        self.saved = [{'name': 'Home', 'priority': 20, 'active': True},
                      {'name': 'Cabin', 'priority': 10, 'active': False}]

    def saved_networks(self):
        return self.saved

    def delete_network(self, name):
        self.calls.append(('delete', name))

    def set_priority(self, name, priority):
        self.calls.append(('priority', name, priority))

    def list_timezones(self):
        return ['America/Anchorage', 'UTC']

    def set_timezone(self, tz):
        self.calls.append(('timezone', tz))

    def set_wifi_country(self, country):
        self.calls.append(('country', country))

    def hostname(self):
        return 'weatherstation'

    def reboot(self):
        self.calls.append(('reboot',))

    def shutdown(self):
        self.calls.append(('shutdown',))


class WebAppTest(TempStationTest):
    def setUp(self):
        super().setUp()
        settings.save(zip='99654', city='Wasilla')
        self.cfg = settings.load()
        self.monitor = FakeMonitor()
        self.net = FakeNet()
        self.renders = []
        geo = mock.Mock()
        geo.lookup.return_value = {'zip': '99501', 'city': 'Anchorage'}
        app = webapp.create_app(self.monitor, lambda: self.renders.append(1), net=self.net, geo=geo)
        app.config['TESTING'] = True
        self.client = app.test_client()

    def csrf(self, path, env=LAN_CLIENT):
        page = self.client.get(path, environ_base=env).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)

    def post(self, path, data, env=LAN_CLIENT, form_page=None):
        data = dict(data, csrf_token=self.csrf(form_page or path, env))
        return self.client.post(path, data=data, environ_base=env)

    def login(self, password=None, env=LAN_CLIENT):
        return self.post('/login', {'password': password or self.cfg['hotspot_psk']}, env)

    def set_admin_password(self):
        settings.save(admin_password_hash=generate_password_hash('correct horse'))
        self.login('correct horse')

    def test_pages_need_login(self):
        for path in ('/', '/wifi', '/networks', '/settings', '/status'):
            response = self.client.get(path, environ_base=LAN_CLIENT)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response.location.endswith('/login'), path)

    def test_post_without_csrf_is_rejected(self):
        response = self.client.post('/login', data={'password': self.cfg['hotspot_psk']},
                                    environ_base=LAN_CLIENT)
        self.assertEqual(response.status_code, 400)

    def test_first_login_forces_password_change(self):
        response = self.login()
        self.assertEqual(response.status_code, 302)
        response = self.client.get('/status', environ_base=LAN_CLIENT)
        self.assertTrue(response.location.endswith('/password'))

        response = self.post('/password', {'password': 'short', 'confirm': 'short'})
        self.assertIn('at least 8', response.get_data(as_text=True))
        response = self.post('/password', {'password': 'correct horse', 'confirm': 'correct horse'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get('/status', environ_base=LAN_CLIENT).status_code, 200)

        # The hotspot password no longer works once an admin password is set
        self.client.post('/logout', data={'csrf_token': self.csrf('/status')}, environ_base=LAN_CLIENT)
        response = self.login()
        self.assertIn('Wrong password', response.get_data(as_text=True))

    def test_login_rate_limited(self):
        for _ in range(webapp.LOGIN_ATTEMPTS):
            self.login('nope')
        self.assertEqual(self.login().status_code, 429)
        # Another address is not affected
        self.assertEqual(self.login(env={'REMOTE_ADDR': '192.168.1.99'}).status_code, 302)

    def test_captive_portal_redirect(self):
        runtime_state.update(mode='hotspot')
        response = self.client.get('/generate_204', base_url='http://connectivitycheck.gstatic.com',
                                   environ_base=HOTSPOT_CLIENT)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, 'http://10.42.0.1/')
        # LAN users of a forced hotspot are not redirected to an address they can't reach
        response = self.client.get('/login', base_url='http://weatherstation.local',
                                   environ_base=LAN_CLIENT)
        self.assertEqual(response.status_code, 200)

    def test_index_depends_on_where_you_are(self):
        self.set_admin_password()
        self.assertTrue(self.client.get('/', environ_base=LAN_CLIENT).location.endswith('/status'))
        self.login('correct horse', env=HOTSPOT_CLIENT)
        self.assertTrue(self.client.get('/', environ_base=HOTSPOT_CLIENT).location.endswith('/wifi'))

    def test_wizard_connects_with_scanned_security(self):
        runtime_state.update(scan_results=[
            {'ssid': 'Home', 'signal': 80, 'security': 'WPA3'},
            {'ssid': 'Cafe', 'signal': 50, 'security': ''},
            {'ssid': 'Corp', 'signal': 40, 'security': 'WPA2 802.1X'}])
        self.set_admin_password()
        page = self.client.get('/wifi', environ_base=LAN_CLIENT).get_data(as_text=True)
        self.assertIn('Home', page)
        self.assertIn('Open', page)

        response = self.post('/wifi', {'ssid': 'Home', 'password': 'password1'})
        self.assertIn('Connecting to Home', response.get_data(as_text=True))
        self.post('/wifi', {'ssid': 'Cafe', 'password': ''})
        response = self.post('/wifi', {'ssid': 'Corp', 'password': 'password1'})
        self.assertIn('enterprise security', response.get_data(as_text=True))
        response = self.post('/wifi', {'ssid': 'Home', 'password': 'short'})
        self.assertIn('8 to 63', response.get_data(as_text=True))
        self.assertEqual(self.monitor.calls, [('connect', 'Home', 'password1', 'sae', False),
                                              ('connect', 'Cafe', '', 'none', False)])

    def test_wizard_shows_failed_connect_and_preselects_it(self):
        runtime_state.update(scan_results=[{'ssid': 'Home', 'signal': 80, 'security': 'WPA2'},
                                           {'ssid': 'Cabin', 'signal': 60, 'security': 'WPA2'}],
                             last_connect={'ssid': 'Cabin', 'ok': False, 'reason': 'join',
                                           'time': time.time()})
        self.set_admin_password()
        page = self.client.get('/wifi', environ_base=HOTSPOT_CLIENT).get_data(as_text=True)
        self.assertIn("couldn't join Cabin", page)
        self.assertIn('Check the password', page)
        self.assertRegex(page, r'value="Cabin"[^>]*checked')
        self.assertNotRegex(page, r'value="Home"[^>]*checked')

    def test_wizard_shows_success_and_other_errors(self):
        self.set_admin_password()
        runtime_state.update(last_connect={'ssid': 'Home', 'ok': True, 'reason': '', 'time': time.time()})
        self.assertIn('connected to Home', self.client.get('/wifi', environ_base=LAN_CLIENT).get_data(as_text=True))
        runtime_state.update(last_connect={'ssid': 'Home', 'ok': False, 'reason': 'error', 'time': time.time()})
        self.assertIn('Something went wrong while setting up Home',
                      self.client.get('/wifi', environ_base=LAN_CLIENT).get_data(as_text=True))

    def test_wizard_hides_old_connect_result(self):
        runtime_state.update(scan_results=[{'ssid': 'Home', 'signal': 80, 'security': 'WPA2'}],
                             last_connect={'ssid': 'Home', 'ok': False, 'reason': 'join',
                                           'time': time.time() - webapp.LAST_CONNECT_SHOWN_FOR - 1})
        self.set_admin_password()
        page = self.client.get('/wifi', environ_base=LAN_CLIENT).get_data(as_text=True)
        self.assertNotIn("couldn't join", page)
        self.assertRegex(page, r'value="Home"[^>]*checked')  # first network still picked by default

    def test_manual_network(self):
        self.set_admin_password()
        response = self.post('/wifi/manual', {'ssid': 'Secret', 'password': 'password1',
                                              'security': 'wpa-psk', 'hidden': 'on'})
        self.assertIn('Connecting to Secret', response.get_data(as_text=True))
        self.assertEqual(self.monitor.calls, [('connect', 'Secret', 'password1', 'wpa-psk', True)])

    def test_ssid_is_escaped(self):
        runtime_state.update(scan_results=[{'ssid': '<script>x</script>', 'signal': 80,
                                            'security': 'WPA2'}])
        self.set_admin_password()
        page = self.client.get('/wifi', environ_base=LAN_CLIENT).get_data(as_text=True)
        self.assertNotIn('<script>x', page)

    def test_rescan(self):
        self.set_admin_password()
        self.post('/wifi/rescan', {}, form_page='/wifi')
        self.assertEqual(self.monitor.calls, [('rescan',)])

    def test_networks_forget_and_move(self):
        self.set_admin_password()
        self.post('/networks/forget', {'name': 'Cabin'}, form_page='/networks')
        self.post('/networks/move', {'name': 'Cabin', 'direction': 'up'}, form_page='/networks')
        self.assertEqual(self.net.calls, [('delete', 'Cabin'), ('priority', 'Cabin', 20),
                                          ('priority', 'Home', 10)])

    def test_settings_save(self):
        self.set_admin_password()
        response = self.post('/settings', {'city': 'Palmer', 'zip': '99645', 'units': 'metric',
                                           'timezone': 'America/Anchorage', 'wifi_country': 'ca',
                                           'owm_api_key': ''})
        self.assertEqual(response.status_code, 302)
        cfg = settings.load()
        self.assertEqual((cfg['city'], cfg['zip'], cfg['units'], cfg['timezone'], cfg['wifi_country']),
                         ('Palmer', '99645', 'metric', 'America/Anchorage', 'CA'))
        self.assertEqual(cfg['owm_api_key'], '')  # blank keeps the current value
        self.assertEqual(self.net.calls, [('timezone', 'America/Anchorage'), ('country', 'CA')])
        self.assertEqual(self.renders, [1])

    def test_settings_rejects_bad_zip(self):
        self.set_admin_password()
        response = self.post('/settings', {'city': 'X', 'zip': '123', 'units': 'imperial',
                                           'timezone': '', 'wifi_country': 'US'})
        self.assertIn('5-digit', response.get_data(as_text=True))
        self.assertEqual(settings.load()['zip'], '99654')

    def test_detect_location(self):
        self.set_admin_password()
        self.post('/settings/detect', {}, form_page='/settings')
        self.assertEqual(settings.load()['city'], 'Anchorage')

    def test_status_and_actions(self):
        runtime_state.update(mode='online', ip='192.168.1.50', ssid='Home',
                             indoor={'temp': 70, 'humidity': 45, 'unit': 'F'})
        self.set_admin_password()
        page = self.client.get('/status', environ_base=LAN_CLIENT).get_data(as_text=True)
        self.assertIn('Connected to Home', page)
        self.assertIn('weatherstation.local', page)
        self.assertIn('70°F', page)
        self.post('/action', {'name': 'refresh'}, form_page='/status')
        self.post('/action', {'name': 'force_hotspot'}, form_page='/status')
        self.assertEqual(self.renders, [1])
        self.assertEqual(self.monitor.calls, [('force_hotspot',)])
        with mock.patch.object(webapp.threading, 'Timer') as timer:
            self.post('/action', {'name': 'reboot'}, form_page='/status')
        timer.assert_called_once_with(2, self.net.reboot)


if __name__ == '__main__':
    unittest.main()
