import glob
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

from tests import TESTS_DIR

PROJECT_DIR = os.path.dirname(TESTS_DIR)
INSTALL_SH = os.path.join(PROJECT_DIR, 'install.sh')

# Trimmed versions of a stock Bookworm Pi 4 cmdline.txt and config.txt
CMDLINE = ('console=serial0,115200 console=tty1 root=PARTUUID=abcd-02 rootfstype=ext4 fsck.repair=yes '
           'rootwait quiet splash\n')
CONFIG = ('dtparam=audio=on\n'
          'camera_auto_detect=1\n'
          'arm_64bit=1\n'
          '\n'
          '[cm4]\n'
          'otg_mode=1\n'
          '\n'
          '[pi4]\n'
          'arm_boost=1\n')


class ConfigureBootTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.write('cmdline.txt', CMDLINE)
        self.write('config.txt', CONFIG)

    def write(self, name, text):
        with open(os.path.join(self.tmp.name, name), 'w') as out_file:
            out_file.write(text)

    def read(self, name):
        with open(os.path.join(self.tmp.name, name)) as in_file:
            return in_file.read()

    def configure(self):
        # Source the installer (main does not run) and call only the boot step
        script = 'source "$1"; configure_boot "$2"; echo "CHANGED=$BOOT_CHANGED"'
        result = subprocess.run(['bash', '-c', script, 'test', INSTALL_SH, self.tmp.name],
                                capture_output=True, text=True, check=True)
        return result.stdout, result.stderr

    def backups(self):
        return sorted(os.path.basename(p) for p in glob.glob(self.tmp.name + '/*.epaper-bak-*'))

    def test_fresh_pi(self):
        out, _ = self.configure()
        self.assertIn('CHANGED=1', out)
        self.assertEqual(self.read('cmdline.txt'), CMDLINE)  # the serial console is no concern now
        config = self.read('config.txt')
        self.assertTrue(config.startswith(CONFIG))  # nothing existing is touched
        # New lines go under [all], not inside the [pi4] section that ended the file
        self.assertTrue(config.endswith('\n[all]\n# Added by the epaper_clock installer\n'
                                        'dtparam=spi=on\ndtparam=i2c_arm=on\n'))
        self.assertNotIn('enable_uart', config)
        self.assertNotIn('disable-bt', config)
        self.assertEqual(self.backups(), [b for b in self.backups() if b.startswith('config.txt')])
        self.assertEqual(len(self.backups()), 1)

    def test_second_run_changes_nothing(self):
        self.configure()
        cmdline, config, backups = self.read('cmdline.txt'), self.read('config.txt'), self.backups()
        out, _ = self.configure()
        self.assertIn('CHANGED=0', out)
        self.assertEqual(self.read('cmdline.txt'), cmdline)
        self.assertEqual(self.read('config.txt'), config)
        self.assertEqual(self.backups(), backups)

    def test_existing_settings_are_respected(self):
        self.write('config.txt', 'dtparam=spi=off\ndtparam=i2c_arm=on\n')
        out, _ = self.configure()
        self.assertIn('CHANGED=1', out)
        self.assertEqual(self.read('config.txt'), 'dtparam=spi=on\ndtparam=i2c_arm=on\n')

    def test_upgraded_install_keeps_its_uart_lines(self):
        # Lines a 4.3" UART-display install added are harmless and stay
        old = CONFIG + '\n[all]\n# Added by the epaper_clock installer\nenable_uart=1\ndtoverlay=disable-bt\n'
        self.write('config.txt', old)
        self.configure()
        config = self.read('config.txt')
        self.assertTrue(config.startswith(old))
        self.assertTrue(config.endswith('dtparam=spi=on\ndtparam=i2c_arm=on\n'))

    def test_packages(self):
        result = subprocess.run(['bash', '-c', 'source "$1"; echo "${APT_PACKAGES[@]}"', 'test',
                                 INSTALL_SH], capture_output=True, text=True, check=True)
        packages = result.stdout.split()
        for needed in ('python3-pil', 'python3-spidev', 'python3-smbus2', 'python3-gpiozero',
                       'python3-lgpio', 'i2c-tools'):
            self.assertIn(needed, packages)
        for gone in ('python3-serial', 'python3-pip', 'build-essential'):
            self.assertNotIn(gone, packages)

    def test_main_does_not_run_when_sourced(self):
        result = subprocess.run(['bash', '-c', 'source "$1"; echo sourced', 'test', INSTALL_SH],
                                capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), 'sourced')


# Runs inside the installed copy: serves the login page and stylesheet from its own templates
WEB_CHECK = """
import sys
from epaper_station import runtime_state, webapp
runtime_state.STATE_DIR = sys.argv[1]
class Monitor(object):
    def touch(self):
        pass
client = webapp.create_app(Monitor(), lambda: None).test_client()
login = client.get('/login', environ_base={'REMOTE_ADDR': '192.168.1.20'})
css = client.get('/static/style.css')
print(login.status_code, b'Admin password' in login.data, css.status_code, webapp.__file__)
"""


class InstallAppTest(unittest.TestCase):
    # Runs the installer's copy step into a temporary folder and checks the result works on its own
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = os.path.join(self.tmp.name, 'epaper_clock')
        os.makedirs(os.path.join(self.dest, 'templates'))
        # Leftovers from an install made before the package layout
        open(os.path.join(self.dest, 'weather_time_render.py'), 'w').close()
        with open(os.path.join(self.dest, 'config.json'), 'w') as out_file:
            json.dump({'owm_api_key': 'kept', 'zip': '99654', 'city': 'Wasilla'}, out_file)
        script = 'source "$1"; INSTALL_DIR="$2"; install_app "$3"'
        subprocess.run(['bash', '-c', script, 'test', INSTALL_SH, self.dest, PROJECT_DIR],
                       capture_output=True, text=True, check=True)

    def run_installed(self, code, *args, env=None):
        # cwd is the install folder, exactly like the service and cron job; the source tree
        # is deliberately not on the path
        return subprocess.run([sys.executable, '-c', code] + list(args), cwd=self.dest, env=env,
                              capture_output=True, text=True, check=True).stdout.split()

    def test_layout(self):
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'epaper_station', 'templates', 'wifi_wizard.html')))
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'config.example.json')))
        for asset in ('DejaVuSans.ttf', 'DejaVuSans-Bold.ttf', 'weathericons-regular.ttf',
                      'DejaVu-LICENSE.txt', 'WeatherIcons-OFL.txt'):
            self.assertTrue(os.path.isfile(os.path.join(self.dest, 'epaper_station', 'assets', asset)),
                            asset)
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'weather_time_render.py')))
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'templates')))

    def test_existing_settings_kept_and_completed(self):
        config_file = os.path.join(self.dest, 'config.json')
        self.assertEqual(stat.S_IMODE(os.stat(config_file).st_mode), 0o600)
        with open(config_file) as in_file:
            cfg = json.load(in_file)
        self.assertNotIn('owm_api_key', cfg)
        self.assertEqual(cfg['location_migration'], 'pending')
        self.assertTrue(cfg['hotspot_psk'])  # created by the installer, before the service starts

    def test_installed_web_app_serves_pages(self):
        status, has_form, css_status, module = self.run_installed(WEB_CHECK, self.tmp.name + '/run')
        self.assertEqual((status, has_form, css_status), ('200', 'True', '200'))
        self.assertTrue(module.startswith(self.dest))

    def test_service_and_cron_modules_import(self):
        code = ('import importlib, sys\n'
                'for name in sys.argv[1:]:\n'
                '    print(importlib.import_module(name).__file__)')
        files = self.run_installed(code, 'epaper_station.manager', 'epaper_station.render',
                                   'epaper_station.weather', 'epaper_station.geocode',
                                   'epaper_station.sensors', 'epaper_station.display')
        self.assertTrue(all(f.startswith(self.dest) for f in files), files)

    def test_installed_copy_draws_with_its_own_fonts(self):
        code = ('from epaper_station import render\n'
                'c = render.Canvas(); c.text(0, 0, "CO₂ 641 ppm", 30)\n'
                'print(render.ASSETS_DIR, c.texts[0][1][2] > 0)')
        assets, drew = self.run_installed(code)
        self.assertTrue(assets.startswith(self.dest))
        self.assertEqual(drew, 'True')

    def test_fresh_install_has_no_preselected_town_and_repeat_keeps_secrets(self):
        os.unlink(os.path.join(self.dest, 'config.json'))
        script = 'source "$1"; INSTALL_DIR="$2"; install_app "$3"'
        command = ['bash', '-c', script, 'test', INSTALL_SH, self.dest, PROJECT_DIR]
        subprocess.run(command, capture_output=True, text=True, check=True)
        with open(os.path.join(self.dest, 'config.json')) as source:
            first = json.load(source)
        self.assertIsNone(first['latitude'])
        self.assertEqual(first['place_name'], '')
        self.assertNotIn('city', first)
        subprocess.run(command, capture_output=True, text=True, check=True)
        with open(os.path.join(self.dest, 'config.json')) as source:
            self.assertEqual(json.load(source), first)

    def test_deploy_files_use_the_package(self):
        with open(os.path.join(PROJECT_DIR, 'deploy', 'epaper-station.service')) as in_file:
            service = in_file.read()
        self.assertIn('WorkingDirectory=/opt/epaper_clock\n', service)
        self.assertIn('ExecStart=/usr/bin/python3 -m epaper_station.manager\n', service)
        with open(os.path.join(PROJECT_DIR, 'deploy', 'epaper_clock.cron')) as in_file:
            self.assertIn('cd /opt/epaper_clock && /usr/bin/python3 -m epaper_station.render',
                          in_file.read())


if __name__ == '__main__':
    unittest.main()
