import glob
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from tests import TESTS_DIR
from epaper_station import updater

PROJECT_DIR = os.path.dirname(TESTS_DIR)
INSTALL_SH = os.path.join(PROJECT_DIR, 'install.sh')

# Trimmed versions of a stock Bookworm Pi 3 cmdline.txt and config.txt (with the usual
# commented-out interface lines, which don't count as switched on)
CMDLINE = ('console=serial0,115200 console=tty1 root=PARTUUID=abcd-02 rootfstype=ext4 fsck.repair=yes '
           'rootwait quiet splash\n')
CONFIG = ('#dtparam=i2c_arm=on\n'
          '#dtparam=spi=on\n'
          'dtparam=audio=on\n'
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
        self.assertEqual(self.read('cmdline.txt'), CMDLINE)  # the serial console is no longer touched
        config = self.read('config.txt')
        self.assertTrue(config.startswith(CONFIG))  # nothing existing is touched
        # New lines go under [all], not inside the [pi4] section that ended the file
        self.assertTrue(config.endswith('\n[all]\n# Added by the epaper_clock installer\n'
                                        'dtparam=spi=on\ndtparam=i2c_arm=on\ndtparam=watchdog=on\n'))
        self.assertNotIn('enable_uart', config)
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

    def test_upgrade_from_uart_display_install(self):
        # An install for the old 4.3" UART display: its lines stay, SPI is switched on
        old = 'dtparam=spi=off\ndtparam=i2c_arm=on\nenable_uart=1\ndtoverlay=disable-bt\n'
        self.write('config.txt', old)
        out, _ = self.configure()
        self.assertIn('CHANGED=1', out)
        self.assertEqual(self.read('config.txt'),
                         'dtparam=spi=on\ndtparam=i2c_arm=on\nenable_uart=1\ndtoverlay=disable-bt\n'
                         '\n[all]\n# Added by the epaper_clock installer\ndtparam=watchdog=on\n')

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
        # The package folder an install made before releases/ left behind
        os.makedirs(os.path.join(self.dest, 'epaper_station'))
        open(os.path.join(self.dest, 'epaper_station', 'old_module.py'), 'w').close()
        # Leftovers from an install made before the package layout
        open(os.path.join(self.dest, 'weather_time_render.py'), 'w').close()
        with open(os.path.join(self.dest, 'config.json'), 'w') as out_file:
            json.dump({'owm_api_key': 'kept', 'zip': '99654', 'city': 'Wasilla'}, out_file)
        self.install()

    def install(self):
        script = 'source "$1"; INSTALL_DIR="$2"; install_app "$3"'
        subprocess.run(['bash', '-c', script, 'test', INSTALL_SH, self.dest, PROJECT_DIR],
                       capture_output=True, text=True, check=True)

    def releases(self):
        return sorted(os.listdir(os.path.join(self.dest, 'releases')))

    def run_installed(self, code, *args, env=None):
        # cwd is the install folder, exactly like the service and cron job; the source tree
        # is deliberately not on the path
        return subprocess.run([sys.executable, '-c', code] + list(args), cwd=self.dest, env=env,
                              capture_output=True, text=True, check=True).stdout.split()

    def test_layout(self):
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'epaper_station', 'templates', 'wifi_wizard.html')))
        self.assertTrue(os.path.isfile(os.path.join(self.dest, 'config.example.json')))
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
        env = dict(os.environ)
        code = ('import importlib, sys\n'
                'for name in sys.argv[1:]:\n'
                '    print(importlib.import_module(name).__file__)')
        files = self.run_installed(code, 'epaper_station.manager', 'epaper_station.render',
                                   'epaper_station.weather', 'epaper_station.geocode', env=env)
        self.assertTrue(all(f.startswith(self.dest) for f in files), files)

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

    def test_release_layout(self):
        self.assertTrue(os.path.islink(os.path.join(self.dest, 'current')))
        self.assertTrue(os.path.islink(os.path.join(self.dest, 'epaper_station')))
        self.assertEqual(os.readlink(os.path.join(self.dest, 'epaper_station')), 'current/epaper_station')
        self.assertFalse(os.path.exists(os.path.join(self.dest, 'epaper_station', 'old_module.py')))
        [name] = self.releases()
        self.assertTrue(name.startswith('dev-'))
        release = os.path.join(self.dest, 'releases', name)
        for part in ('install.sh', 'deploy/epaper-update.timer', 'config.example.json'):
            self.assertTrue(os.path.exists(os.path.join(release, part)), part)
        self.assertTrue(os.access(os.path.join(release, 'install.sh'), os.X_OK))
        self.assertEqual(updater.current_release(self.dest), os.path.realpath(release))

    def test_reinstall_switches_and_keeps_three_versions(self):
        first = self.releases()[0]
        for _ in range(4):
            time.sleep(1.05)  # release folders are named by the second
            self.install()
        names = self.releases()
        self.assertEqual(len(names), 3)
        self.assertNotIn(first, names)
        self.assertEqual(os.path.basename(updater.current_release(self.dest)), names[-1])
        # Settings survive every switch
        with open(os.path.join(self.dest, 'config.json')) as in_file:
            self.assertEqual(json.load(in_file)['location_migration'], 'pending')

    def test_switch_back_to_an_older_version(self):
        old = os.path.join(self.dest, 'releases', self.releases()[0])
        time.sleep(1.05)
        self.install()
        script = 'source "$1"; INSTALL_DIR="$2"; switch_release "$3"'
        subprocess.run(['bash', '-c', script, 'test', INSTALL_SH, self.dest, old],
                       capture_output=True, text=True, check=True)
        self.assertEqual(updater.current_release(self.dest), os.path.realpath(old))
        self.assertEqual(self.run_installed('import epaper_station.updater as u; print(u.__file__)')[0],
                         os.path.join(self.dest, 'epaper_station', 'updater.py'))

    def run_main(self, script_path, *args):
        # main() with the steps that need root replaced by notes
        script = ('source "$1"; INSTALL_DIR="$2"; LOG_FILE=/dev/null; shift 2\n'
                  'check_system() { :; }\n'
                  'install_packages() { echo "packages $*"; }\n'
                  'configure_boot() { :; }\n'
                  'boot_dir() { echo /nonexistent; }\n'
                  'load_i2c_module() { :; }\n'
                  'install_system_files() { echo "system files from $1"; }\n'
                  'verify() { echo verify; }\n'
                  'summary() { :; }\n'
                  'main "$@"')
        return subprocess.run(['bash', '-c', script, 'test', script_path, self.dest] + list(args),
                              capture_output=True, text=True)

    def test_update_and_activate_modes(self):
        old = os.path.join(self.dest, 'releases', self.releases()[0])
        time.sleep(1.05)
        result = self.run_main(INSTALL_SH, '--update')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('packages 1', result.stdout)        # only missing packages
        self.assertNotIn('verify', result.stdout)          # the updater does its own checks
        self.assertEqual(len(self.releases()), 2)
        self.assertNotEqual(updater.current_release(self.dest), os.path.realpath(old))

        # Going back runs the old version's own installer
        result = self.run_main(os.path.join(old, 'install.sh'), '--activate')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(updater.current_release(self.dest), os.path.realpath(old))
        self.assertIn('system files from ' + old, result.stdout)
        self.assertEqual(len(self.releases()), 2)

        # --activate refuses to run from anywhere else
        result = self.run_main(INSTALL_SH, '--activate')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(updater.current_release(self.dest), os.path.realpath(old))

    def test_deploy_files_use_the_package(self):
        with open(os.path.join(PROJECT_DIR, 'deploy', 'epaper-station.service')) as in_file:
            service = in_file.read()
        self.assertIn('WorkingDirectory=/opt/epaper_clock\n', service)
        self.assertIn('ExecStart=/usr/bin/python3 -m epaper_station.manager\n', service)
        with open(os.path.join(PROJECT_DIR, 'deploy', 'epaper_clock.cron')) as in_file:
            self.assertIn('cd /opt/epaper_clock && /usr/bin/python3 -m epaper_station.render',
                          in_file.read())
        with open(os.path.join(PROJECT_DIR, 'deploy', 'epaper-update.service')) as in_file:
            service = in_file.read()
        self.assertIn('WorkingDirectory=/opt/epaper_clock\n', service)
        self.assertIn('ExecStart=/usr/bin/python3 -m epaper_station.updater run\n', service)

    def test_robustness_files(self):
        def read(name):
            with open(os.path.join(PROJECT_DIR, 'deploy', name)) as in_file:
                return in_file.read()
        self.assertIn('| /usr/bin/systemd-cat -t epaper-render', read('epaper_clock.cron'))
        journal = read('journald-epaper.conf')
        self.assertIn('[Journal]\n', journal)
        self.assertIn('SystemMaxUse=32M\n', journal)
        self.assertIn('wifi.powersave = 2\n', read('wifi-powersave.conf'))
        self.assertIn('RuntimeWatchdogSec=15\n', read('watchdog.conf'))
        self.assertIn('LogRateLimitBurst=', read('tailscaled-journal.conf'))
        with open(INSTALL_SH) as in_file:
            installer = in_file.read()
        for name in ('journald-epaper.conf', 'wifi-powersave.conf', 'watchdog.conf',
                     'tailscaled-journal.conf'):
            self.assertIn('$src/deploy/' + name, installer)


class ConfigureLocaleTest(unittest.TestCase):
    # SSH from a Mac sends en_US.UTF-8; the installer makes sure the Pi has it
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gen = os.path.join(self.tmp.name, 'locale.gen')
        self.ran = os.path.join(self.tmp.name, 'ran')

    def run_step(self, content):
        with open(self.gen, 'w') as out_file:
            out_file.write(content)
        script = ('source "$1"; LOCALE_GEN="$2"; LOCALE_GEN_CMD=fake_gen\n'
                  'RAN="$3"; fake_gen() { echo x >> "$RAN"; }; configure_locale')
        subprocess.run(['bash', '-c', script, 'test', INSTALL_SH, self.gen, self.ran], check=True,
                       stdout=subprocess.DEVNULL)
        with open(self.gen) as in_file:
            result = in_file.read()
        runs = 0
        if os.path.exists(self.ran):
            with open(self.ran) as in_file:
                runs = len(in_file.readlines())
        return result, runs

    def test_uncomments_commented_locale(self):
        result, runs = self.run_step('# en_US ISO-8859-1\n# en_US.UTF-8 UTF-8\nen_GB.UTF-8 UTF-8\n')
        self.assertEqual(result, '# en_US ISO-8859-1\nen_US.UTF-8 UTF-8\nen_GB.UTF-8 UTF-8\n')
        self.assertEqual(runs, 1)

    def test_adds_missing_locale(self):
        result, runs = self.run_step('en_GB.UTF-8 UTF-8\n')
        self.assertEqual(result, 'en_GB.UTF-8 UTF-8\nen_US.UTF-8 UTF-8\n')
        self.assertEqual(runs, 1)

    def test_second_run_changes_nothing(self):
        result, runs = self.run_step('en_US.UTF-8 UTF-8\n')
        self.assertEqual(result, 'en_US.UTF-8 UTF-8\n')
        self.assertEqual(runs, 0)


if __name__ == '__main__':
    unittest.main()
