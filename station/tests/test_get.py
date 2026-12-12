import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import textwrap
import unittest

from tests import TESTS_DIR

PROJECT_DIR = os.path.dirname(TESTS_DIR)
GET_SH = os.path.join(PROJECT_DIR, 'get.sh')
API = 'https://api.github.com/repos/r0tifer/weatherBox'

# Stands in for curl: serves URLs from a JSON map of url -> local file, and logs each call
FAKE_CURL = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, shutil, sys
    args = sys.argv[1:]
    out = args[args.index('-o') + 1]
    url = args[-1]
    with open(os.environ['FAKE_LOG'], 'a') as log:
        log.write(json.dumps(args) + '\\n')
    files = json.load(open(os.environ['FAKE_MAP']))
    if url not in files:
        sys.exit(22)
    shutil.copy(files[url], out)
''')

# install.sh inside the fake archive: records how it was called
FAKE_INSTALL = textwrap.dedent('''\
    #!/bin/bash
    here="$(cd "$(dirname "$0")" && pwd)"
    {
      echo "ARGS=$*"
      [ -f "$here/personal.json" ] && echo "PERSONAL=$(cat "$here/personal.json")"
      echo "PACKAGE=$(cat "$here/epaper_station/__init__.py")"
    } > "$INSTALL_LOG"
''')


class GetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.bin = self.path('bin')
        os.makedirs(self.bin)
        self.script('bin/curl', FAKE_CURL)
        self.script('bin/id', '#!/bin/sh\necho 0\n')   # pretend to be root
        self.files = {}
        self.cwd = self.path('cwd')
        os.makedirs(self.cwd)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def script(self, name, text):
        with open(self.path(name), 'w') as out_file:
            out_file.write(text)
        os.chmod(self.path(name), 0o755)

    def release(self, tag, checksum=None, with_assets=True):
        version = tag.lstrip('v')
        name = 'weatherbox-{}.tar.gz'.format(version)
        archive = self.path(name)
        with tarfile.open(archive, 'w:gz') as tar:
            def add(member, data, mode=0o644):
                info = tarfile.TarInfo('weatherbox-{}/{}'.format(version, member))
                info.size, info.mode = len(data), mode
                tar.addfile(info, io.BytesIO(data))
            add('install.sh', FAKE_INSTALL.encode(), 0o755)
            add('epaper_station/__init__.py', "__version__ = '{}'".format(version).encode())
        with open(archive, 'rb') as in_file:
            digest = checksum or hashlib.sha256(in_file.read()).hexdigest()
        with open(archive + '.sha256', 'w') as out_file:
            out_file.write('{}  {}\n'.format(digest, name))
        assets = []
        if with_assets:
            for asset in (name, name + '.sha256'):
                url = '{}/releases/assets/{}'.format(API, asset)
                assets.append({'name': asset, 'url': url})
                self.files[url] = self.path(asset)
        release_json = self.path('release-{}.json'.format(tag))
        with open(release_json, 'w') as out_file:
            json.dump({'tag_name': tag, 'assets': assets}, out_file)
        return release_json

    def run_get(self, *args, env=None):
        with open(self.path('map.json'), 'w') as out_file:
            json.dump(self.files, out_file)
        full_env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ['PATH'],
                        FAKE_MAP=self.path('map.json'), FAKE_LOG=self.path('curl.log'),
                        INSTALL_LOG=self.path('install.log'))
        full_env.pop('GITHUB_TOKEN', None)
        full_env.update(env or {})
        with open(GET_SH) as script:
            # Piped in like "curl ... | sudo bash -s -- args"
            return subprocess.run(['bash', '-s', '--'] + list(args), stdin=script, cwd=self.cwd,
                                  env=full_env, capture_output=True, text=True, timeout=60)

    def installed(self):
        with open(self.path('install.log')) as in_file:
            return in_file.read()

    def curl_calls(self):
        with open(self.path('curl.log')) as in_file:
            return [json.loads(line) for line in in_file]

    def test_installs_latest_release(self):
        self.files[API + '/releases/latest'] = self.release('v1.3.0')
        result = self.run_get('--reboot')
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.installed()
        self.assertIn('ARGS=--reboot', log)
        self.assertIn("__version__ = '1.3.0'", log)
        self.assertNotIn('PERSONAL=', log)
        self.assertIn('Installing weatherBox v1.3.0', result.stdout)

    def test_specific_version(self):
        self.files[API + '/releases/tags/v1.2.0'] = self.release('v1.2.0')
        result = self.run_get('--version', '1.2.0', '--tailscale')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('ARGS=--tailscale', self.installed())
        self.assertIn("'1.2.0'", self.installed())

    def test_personal_json_from_current_folder(self):
        self.files[API + '/releases/latest'] = self.release('v1.3.0')
        with open(os.path.join(self.cwd, 'personal.json'), 'w') as out_file:
            out_file.write('{"12-25": "Merry Christmas!"}')
        result = self.run_get()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PERSONAL={"12-25": "Merry Christmas!"}', self.installed())

    def test_bad_checksum_installs_nothing(self):
        self.files[API + '/releases/latest'] = self.release('v1.3.0', checksum='0' * 64)
        result = self.run_get()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('checksum', result.stderr)
        self.assertFalse(os.path.exists(self.path('install.log')))

    def test_release_without_archive(self):
        self.files[API + '/releases/latest'] = self.release('v1.3.0', with_assets=False)
        result = self.run_get()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('has no weatherbox-1.3.0.tar.gz', result.stderr)

    def test_no_release_mentions_private_repo(self):
        result = self.run_get()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('private', result.stderr)

    def test_token_is_sent(self):
        self.files[API + '/releases/latest'] = self.release('v1.3.0')
        result = self.run_get(env={'GITHUB_TOKEN': 'github_pat_test'})
        self.assertEqual(result.returncode, 0, result.stderr)
        for call in self.curl_calls():
            self.assertIn('Authorization: Bearer github_pat_test', call)

    def test_no_token_no_header(self):
        self.files[API + '/releases/latest'] = self.release('v1.3.0')
        self.run_get()
        for call in self.curl_calls():
            self.assertFalse(any(arg.startswith('Authorization') for arg in call))


if __name__ == '__main__':
    unittest.main()
