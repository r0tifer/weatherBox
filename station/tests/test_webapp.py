import re
import time
import unittest
from unittest import mock

from tests.helpers import TempStationTest
from werkzeug.security import generate_password_hash
from epaper_station import updater, netctl, runtime_state, settings, webapp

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

    def start_update(self):
        self.calls.append(('start_update',))


class WebAppTest(TempStationTest):
    def setUp(self):
        super().setUp()
        settings.save(place_name='Wasilla, Alaska, US', latitude=61.58, longitude=-149.44)
        self.cfg = settings.load()
        self.monitor = FakeMonitor()
        self.net = FakeNet()
        self.renders = []
        geo = mock.Mock()
        geo.search.return_value = [dict(label='Palmer, Alaska, US', lat=61.6, lon=-149.1, timezone='America/Anchorage')]
        self.geo = geo
        self.actions = mock.Mock()
        app = webapp.create_app(self.monitor, lambda: self.renders.append(1), net=self.net, geo=geo,
                                actions=self.actions)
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

    def search(self):
        return self.post('/settings/search', {'town': 'Wasilla'}, form_page='/settings')

    def test_settings_save(self):
        self.set_admin_password()
        self.search()
        self.assertIn('Palmer, Alaska, US', self.client.get('/settings').get_data(as_text=True))
        response = self.post('/settings', {'place_choice': '0', 'units': 'metric',
                                           'wifi_country': 'ca', 'latitude': '90'})
        self.assertEqual(response.status_code, 302)
        cfg = settings.load()
        self.assertEqual((cfg['place_name'], cfg['latitude'], cfg['units'], cfg['timezone']),
                         ('Palmer, Alaska, US', 61.6, 'metric', 'America/Anchorage'))
        self.assertEqual(self.net.calls, [('country', 'CA'), ('timezone', 'America/Anchorage')])
        self.assertEqual(self.renders, [1])

    def test_settings_validation_has_no_side_effects(self):
        self.set_admin_password()
        self.search()
        response = self.post('/settings', {'place_choice': '0', 'units': 'bad', 'wifi_country': 'CA'})
        self.assertIn('Choose', response.get_data(as_text=True))
        self.assertEqual(self.net.calls, [])
        self.assertEqual(settings.load()['latitude'], 61.58)

    def test_invalid_and_expired_selection(self):
        self.set_admin_password()
        for choice in ('0', '-1', 'bad'):
            response = self.post('/settings', {'place_choice': choice, 'units': 'metric', 'wifi_country': 'US'})
            self.assertIn('Search for your town again', response.get_data(as_text=True))
        self.search()
        with self.client.session_transaction() as session:
            session['place_search_time'] = 0
        response = self.post('/settings', {'place_choice': '0', 'units': 'metric', 'wifi_country': 'US'})
        self.assertIn('Search for your town again', response.get_data(as_text=True))
        self.assertEqual(self.net.calls, [])

    def test_units_change_needs_no_search(self):
        self.set_admin_password()
        self.post('/settings', {'units': 'metric', 'wifi_country': 'US'})
        self.assertEqual(settings.load()['units'], 'metric')
        self.assertEqual(self.net.calls, [])

    def test_search_errors_and_empty_results(self):
        self.set_admin_password()
        self.geo.search.return_value = []
        self.search()
        self.assertIn('No towns found', self.client.get('/settings').get_data(as_text=True))
        self.geo.search.side_effect = OSError('private technical detail')
        self.search()
        page = self.client.get('/settings').get_data(as_text=True)
        self.assertIn('Could not search', page)
        self.assertNotIn('private technical detail', page)

    def test_timezone_failure_preserves_settings(self):
        self.set_admin_password()
        self.search()
        before = settings.load()
        with mock.patch.object(self.net, 'set_timezone', side_effect=netctl.NetError('failed')):
            response = self.post('/settings', {'place_choice': '0', 'units': 'metric', 'wifi_country': 'US'})
        self.assertIn('Could not apply', response.get_data(as_text=True))
        self.assertEqual(settings.load(), before)
        self.assertEqual(self.renders, [])

    def test_search_guard(self):
        response = self.post('/settings/search', {'town': 'Wasilla'}, form_page='/login')
        self.assertEqual(response.status_code, 302)
        self.geo.search.assert_not_called()
        self.set_admin_password()
        self.assertEqual(self.client.post('/settings/search', data={'town': 'Wasilla'}).status_code, 400)
        self.geo.search.assert_not_called()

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

    def test_software_version_and_update_check(self):
        self.set_admin_password()
        with mock.patch.object(updater, 'DATA_DIR', self.tmp.name + '/var'):
            page = self.client.get('/status', environ_base=LAN_CLIENT).get_data(as_text=True)
            self.assertIn('Version dev · Not checked yet', page)
            updater.write_status(result='rolled_back', failed_version='1.3', time=0)
            page = self.client.get('/status', environ_base=LAN_CLIENT).get_data(as_text=True)
            self.assertIn('Version 1.3 did not start properly', page)
        response = self.post('/action', {'name': 'check_update'}, form_page='/status')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.net.calls, [('start_update',)])

    def test_shutdown_and_factory_reset_actions(self):
        self.set_admin_password()
        page = self.client.get('/status', environ_base=LAN_CLIENT).get_data(as_text=True)
        self.assertIn('Factory reset', page)
        for name, method in (('shutdown', self.actions.shutdown),
                             ('factory_reset', self.actions.factory_reset)):
            with mock.patch.object(webapp.threading, 'Timer') as timer:
                response = self.post('/action', {'name': name}, form_page='/status')
            timer.assert_called_once_with(2, method)
            self.assertEqual(response.status_code, 200)

    def test_get_ready_to_gift_action(self):
        self.set_admin_password()
        page = self.client.get('/status', environ_base=LAN_CLIENT).get_data(as_text=True)
        self.assertIn('Get ready to gift', page)
        with mock.patch.object(webapp.threading, 'Timer') as timer:
            response = self.post('/action', {'name': 'gift', 'note': 'Merry Christmas!'},
                                 form_page='/status')
        timer.assert_called_once_with(2, self.actions.get_ready_to_gift, ['Merry Christmas!'])
        self.assertEqual(response.status_code, 200)
        self.assertIn('Once the screen says &#34;Hello!&#34;', response.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
