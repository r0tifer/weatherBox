import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
import urllib.request
from unittest import mock

from tests import TESTS_DIR  # noqa: F401  (sets up sys.path)
from tests.helpers import TempStationTest
from epaper_station import updater


def make_archive(path, version, extra=None, top=None):
    # A release archive like the one the release workflow builds
    top = top or 'weatherbox-' + version
    files = {
        top + '/install.sh': b'#!/bin/bash\n',
        top + '/epaper_station/__init__.py': "__version__ = '{}'\n".format(version).encode(),
    }
    files.update(extra or {})
    with tarfile.open(path, 'w:gz') as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def make_release_dir(install_dir, name, version):
    path = os.path.join(install_dir, 'releases', name)
    os.makedirs(os.path.join(path, 'epaper_station'))
    with open(os.path.join(path, 'epaper_station', '__init__.py'), 'w') as out_file:
        out_file.write("__version__ = '{}'\n".format(version))
    return path


class FakeGitHub:
    # Serves one release whose files live in a folder
    def __init__(self, folder, version, checksum=None):
        self.version = version
        self.archive = os.path.join(folder, 'weatherbox-{}.tar.gz'.format(version))
        make_archive(self.archive, version)
        with open(self.archive, 'rb') as in_file:
            digest = hashlib.sha256(in_file.read()).hexdigest()
        self.checksum = checksum or digest + '  weatherbox-{}.tar.gz\n'.format(version)
        self.downloads = []

    def latest_release(self):
        name = 'weatherbox-{}.tar.gz'.format(self.version)
        return {'tag_name': 'v' + self.version,
                'assets': [{'name': name, 'url': 'archive'},
                           {'name': name + '.sha256', 'url': 'checksum'}]}

    def download(self, asset, dest, limit=None):
        self.downloads.append(asset['url'])
        if asset['url'] == 'archive':
            with open(self.archive, 'rb') as in_file, open(dest, 'wb') as out_file:
                out_file.write(in_file.read())
        else:
            with open(dest, 'w') as out_file:
                out_file.write(self.checksum)


class VersionTest(unittest.TestCase):
    def test_order(self):
        self.assertGreater(updater.parse_version('v1.10'), updater.parse_version('1.9.9'))
        self.assertEqual(updater.parse_version('1.2.0'), updater.parse_version('v1.2'))
        self.assertLess(updater.parse_version('dev'), updater.parse_version('0.0.1'))
        self.assertLess(updater.parse_version('1.2-beta'), updater.parse_version('0.1'))


class UpdaterTest(TempStationTest):
    def setUp(self):
        super().setUp()
        self.install_dir = os.path.join(self.tmp.name, 'opt')
        self.data_dir = os.path.join(self.tmp.name, 'var')
        os.makedirs(self.install_dir)
        patcher = mock.patch.object(updater, 'DATA_DIR', self.data_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.old = make_release_dir(self.install_dir, '1.0.0-1', '1.0.0')
        updater.switch_to(self.old, self.install_dir)
        self.runs = []
        self.healthy = True

    def fake_install(self, args, timeout=None):
        # Stands in for install.sh: --update installs and switches, --activate switches back
        self.runs.append(args)
        script, flag = args
        if flag == '--update':
            version = updater.release_version(os.path.dirname(script))
            new = make_release_dir(self.install_dir, version + '-2', version)
            updater.switch_to(new, self.install_dir)
        else:
            updater.switch_to(os.path.dirname(script), self.install_dir)
        return True

    def make_updater(self, github, cfg=None):
        return updater.Updater(github=github, cfg=cfg or {'auto_update': True},
                               install_dir=self.install_dir,
                               work_dir=os.path.join(self.tmp.name, 'work'),
                               run=self.fake_install, is_healthy=lambda v: self.healthy,
                               now=lambda: 1000)

    def current_version(self):
        return updater.release_version(updater.current_release(self.install_dir))

    def test_installs_a_newer_release(self):
        status = self.make_updater(FakeGitHub(self.tmp.name, '1.1.0')).update()
        self.assertEqual(status['result'], 'updated')
        self.assertEqual(self.current_version(), '1.1.0')
        self.assertEqual(self.runs[0][1], '--update')
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, 'work')))  # cleaned up
        self.assertEqual(updater.describe_status(), 'Updated to version 1.1.0 ({})'.format(
            __import__('time').strftime('%Y-%m-%d %H:%M', __import__('time').localtime(1000))))

    def test_same_or_older_release_is_left_alone(self):
        for version in ('1.0.0', '0.9'):
            github = FakeGitHub(self.tmp.name, version)
            status = self.make_updater(github).update()
            self.assertEqual(status['result'], 'up_to_date')
            self.assertEqual(github.downloads, [])
        self.assertEqual(self.runs, [])

    def test_unhealthy_release_rolls_back_and_is_not_retried(self):
        self.healthy = False
        github = FakeGitHub(self.tmp.name, '1.1.0')
        status = self.make_updater(github).update()
        self.assertEqual(status['result'], 'rolled_back')
        self.assertEqual(status['failed_version'], '1.1.0')
        self.assertEqual(self.current_version(), '1.0.0')
        self.assertEqual(self.runs[1], [os.path.join(self.old, 'install.sh'), '--activate'])
        self.assertIn('did not start properly', updater.describe_status())

        # The next night: the same broken version is skipped
        self.runs.clear()
        github.downloads.clear()
        self.assertEqual(self.make_updater(github).update()['result'], 'rolled_back')
        self.assertEqual(github.downloads, [])
        # ...but a fixed release goes ahead
        self.healthy = True
        status = self.make_updater(FakeGitHub(self.tmp.name, '1.1.1')).update()
        self.assertEqual(status['result'], 'updated')
        self.assertEqual(status['failed_version'], '')

    def test_failed_install_script_rolls_back(self):
        def failing(args, timeout=None):
            self.runs.append(args)
            return args[1] == '--activate' and self.fake_install(args)
        u = self.make_updater(FakeGitHub(self.tmp.name, '1.1.0'))
        u.run = failing
        self.assertEqual(u.update()['result'], 'rolled_back')
        self.assertEqual(self.current_version(), '1.0.0')

    def test_bad_checksum_is_rejected_before_installing(self):
        github = FakeGitHub(self.tmp.name, '1.1.0', checksum='0' * 64 + '  x\n')
        status = self.make_updater(github).update()
        self.assertEqual(status['result'], 'error')
        self.assertIn('checksum', status['message'])
        self.assertEqual(self.runs, [])
        self.assertEqual(self.current_version(), '1.0.0')

    def test_archive_with_wrong_version_is_rejected(self):
        github = FakeGitHub(self.tmp.name, '1.1.0')
        make_archive(github.archive, '1.0.5', top='weatherbox-1.1.0')
        with open(github.archive, 'rb') as in_file:
            github.checksum = hashlib.sha256(in_file.read()).hexdigest()
        status = self.make_updater(github).update()
        self.assertEqual(status['result'], 'error')
        self.assertEqual(self.runs, [])

    def test_turned_off(self):
        github = FakeGitHub(self.tmp.name, '1.1.0')
        status = self.make_updater(github, cfg={'auto_update': False}).update()
        self.assertEqual(status['result'], 'disabled')
        self.assertEqual(github.downloads, [])
        status = self.make_updater(github, cfg={'auto_update': False}).update(force=True)
        self.assertEqual(status['result'], 'updated')

    def test_no_connection_is_recorded(self):
        class Offline:
            def latest_release(self):
                raise updater.UpdateError('no connection to GitHub (timed out)')
        status = self.make_updater(Offline()).update()
        self.assertEqual(status['result'], 'error')
        self.assertIn("Couldn't check for updates: no connection", updater.describe_status())

    def test_release_without_assets_yet(self):
        class Building(FakeGitHub):
            def latest_release(self):
                return {'tag_name': 'v1.1.0', 'assets': []}
        status = self.make_updater(Building(self.tmp.name, '1.1.0')).update()
        self.assertEqual(status['result'], 'error')
        self.assertIn('no weatherbox-1.1.0.tar.gz', status['message'])

    def test_dev_install_takes_the_first_release(self):
        dev = make_release_dir(self.install_dir, 'dev-1', 'dev')
        updater.switch_to(dev, self.install_dir)
        self.assertEqual(self.make_updater(FakeGitHub(self.tmp.name, '0.1')).update()['result'],
                         'updated')

    def test_previous_release(self):
        newer = make_release_dir(self.install_dir, '1.1.0-2', '1.1.0')
        updater.switch_to(newer, self.install_dir)
        self.assertEqual(updater.previous_release(self.install_dir), self.old)


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.archive = os.path.join(self.tmp.name, 'a.tar.gz')
        self.dest = os.path.join(self.tmp.name, 'out')
        os.makedirs(self.dest)

    def test_normal_archive(self):
        make_archive(self.archive, '1.0')
        top = updater.safe_extract(self.archive, self.dest)
        self.assertTrue(os.path.isfile(os.path.join(top, 'install.sh')))

    def test_path_outside_is_rejected(self):
        make_archive(self.archive, '1.0', extra={'weatherbox-1.0/../../evil': b'x'})
        with self.assertRaises(updater.UpdateError):
            updater.safe_extract(self.archive, self.dest)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, 'evil')))

    def test_links_are_rejected(self):
        with tarfile.open(self.archive, 'w:gz') as tar:
            info = tarfile.TarInfo('weatherbox-1.0/install.sh')
            info.type = tarfile.SYMTYPE
            info.linkname = '/etc/passwd'
            tar.addfile(info)
        with self.assertRaises(updater.UpdateError):
            updater.safe_extract(self.archive, self.dest)


class GitHubTest(unittest.TestCase):
    def test_repo_name_is_checked(self):
        with self.assertRaises(updater.UpdateError):
            updater.GitHub('not a repo')

    def test_token_is_not_sent_to_the_download_host(self):
        handler = updater._DropAuthOnRedirect()
        req = urllib.request.Request('https://api.github.com/repos/a/b/releases/assets/1')
        req.add_unredirected_header('Authorization', 'Bearer secret')
        other = handler.redirect_request(req, None, 302, 'Found', {},
                                         'https://objects.githubusercontent.com/x')
        self.assertIsNone(other.get_header('Authorization'))
        same = handler.redirect_request(req, None, 302, 'Found', {},
                                        'https://api.github.com/other')
        self.assertIsNotNone(same)

    def test_release_parsing(self):
        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class Opener:
            def open(self, req, timeout=None):
                self.req = req
                return Response(json.dumps({'tag_name': 'v2.0'}).encode())
        opener = Opener()
        gh = updater.GitHub('r0tifer/weatherBox', token='t', opener=opener)
        self.assertEqual(gh.latest_release()['tag_name'], 'v2.0')
        self.assertTrue(opener.req.full_url.endswith('/repos/r0tifer/weatherBox/releases/latest'))
        self.assertEqual(opener.req.unredirected_hdrs.get('Authorization'), 'Bearer t')


class HealthTest(unittest.TestCase):
    def test_waits_for_the_web_page_then_checks_again(self):
        answers = iter([False, False, True, True])
        clock = iter(range(0, 1000, 5))
        ok = updater.healthy('1.1', clock=lambda: next(clock), sleep=lambda s: None,
                             check_http=lambda: next(answers), check_service=lambda: True,
                             check_selftest=lambda expected_version: True)
        self.assertTrue(ok)

    def test_gives_up_after_the_timeout(self):
        clock = iter(range(0, 1000, 30))
        ok = updater.healthy('1.1', clock=lambda: next(clock), sleep=lambda s: None,
                             check_http=lambda: False, check_service=lambda: True,
                             check_selftest=lambda expected_version: True)
        self.assertFalse(ok)

    def test_crash_after_starting_fails(self):
        answers = iter([True, False])
        ok = updater.healthy('1.1', clock=lambda: 0, sleep=lambda s: None,
                             check_http=lambda: next(answers), check_service=lambda: True,
                             check_selftest=lambda expected_version: True)
        self.assertFalse(ok)

    def test_selftest_must_pass(self):
        self.assertFalse(updater.healthy('1.1', check_selftest=lambda expected_version: False))


if __name__ == '__main__':
    unittest.main()
