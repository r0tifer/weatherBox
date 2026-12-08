# -*- coding:utf-8 -*-

# Automatic updates from GitHub releases (python3 -m epaper_station.updater run).
#
# The epaper-update.timer runs this once a night. When the repository has a newer release it:
#   1. downloads the release archive and checks it against the release's SHA-256 file,
#   2. unpacks it and runs its install.sh --update, which installs it into
#      /opt/epaper_clock/releases/<version>-<time>/ and switches /opt/epaper_clock/current to it,
#   3. waits up to 2 minutes for the station to come back healthy, and
#   4. if it doesn't, switches back to the release that was running before.
# Settings (config.json) live outside the release folders, so an update never touches them.
#
# Every module this file needs is imported at the top: the update swaps the code under the
# running process, and the rollback must keep using the old code.

import argparse
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, runtime_state, settings

INSTALL_DIR = settings.PROJECT_DIR
DATA_DIR = '/var/lib/epaper_clock'
TOKEN_FILE = '/etc/epaper_clock/github-token'
API_URL = 'https://api.github.com'
ASSET_PREFIX = 'weatherbox-'
MAX_DOWNLOAD = 50 * 1024 * 1024
HEALTH_TIMEOUT = 120      # seconds the new release gets to answer
HEALTH_SETTLE = 20        # then it must still answer this much later (catches crash loops)
INSTALL_TIMEOUT = 30 * 60
HTTP_TIMEOUT = 30
VERSION_RE = re.compile(r'^\d+(\.\d+){0,3}$')

log = logging.getLogger('epaper_station.updater')


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------------------------------------
# Versions

def parse_version(text):
    # '1.2.0' -> (1, 2, 0); 'v1.2' -> (1, 2). Anything else (such as 'dev') sorts below every release.
    text = (text or '').strip()
    if text[:1] in ('v', 'V'):
        text = text[1:]
    if not VERSION_RE.match(text):
        return (-1,)
    parts = [int(p) for p in text.split('.')]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def clean_version(tag):
    tag = (tag or '').strip()
    return tag[1:] if tag[:1] in ('v', 'V') else tag


# ---------------------------------------------------------------------------------------------
# State kept between runs, shown on the Status page

def status_file():
    return os.path.join(DATA_DIR, 'update.json')


def read_status():
    try:
        with open(status_file(), 'r') as in_file:
            data = json.load(in_file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_status(**updates):
    data = read_status()
    data.update(updates)
    os.makedirs(DATA_DIR, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=DATA_DIR, prefix='.update-', suffix='.json')
    try:
        with os.fdopen(fd, 'w') as out_file:
            json.dump(data, out_file, indent=2, sort_keys=True)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, status_file())
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    return data


def describe_status(status=None):
    # One line for people: what the last update run did
    status = read_status() if status is None else status
    result = status.get('result')
    when = status.get('time')
    stamp = time.strftime('%Y-%m-%d %H:%M', time.localtime(when)) if when else ''
    text = {
        'up_to_date': 'Up to date',
        'updated': 'Updated to version {}'.format(status.get('version', '?')),
        'rolled_back': 'Version {} did not start properly, so the station went back to the '
                       'previous version'.format(status.get('failed_version', '?')),
        'disabled': 'Automatic updates are off',
        'error': "Couldn't check for updates: {}".format(status.get('message', 'unknown error')),
    }.get(result)
    if not text:
        return 'Not checked yet'
    return '{} ({})'.format(text, stamp) if stamp else text


# ---------------------------------------------------------------------------------------------
# GitHub

class _DropAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    # Release downloads redirect to a storage host that rejects a GitHub token, so the token
    # only goes to the host it was meant for
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != \
                urllib.parse.urlsplit(req.full_url).netloc:
            for name in ('Authorization',):
                new.headers.pop(name, None)
                new.unredirected_hdrs.pop(name, None)
        return new


def read_token(path=None):
    try:
        with open(path or TOKEN_FILE, 'r') as in_file:
            return in_file.read().strip() or None
    except OSError:
        return None


class GitHub:
    def __init__(self, repo, token=None, opener=None):
        if not re.match(r'^[\w.-]+/[\w.-]+$', repo or ''):
            raise UpdateError('update_repo should look like owner/name, not {!r}'.format(repo))
        self.repo = repo
        self.token = token
        self.opener = opener or urllib.request.build_opener(_DropAuthOnRedirect)

    def _request(self, url, accept):
        req = urllib.request.Request(url, headers={
            'Accept': accept, 'User-Agent': 'weatherbox-updater',
            'X-GitHub-Api-Version': '2022-11-28'})
        if self.token:
            req.add_unredirected_header('Authorization', 'Bearer ' + self.token)
        try:
            return self.opener.open(req, timeout=HTTP_TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code == 404 and not self.token:
                raise UpdateError('no release found (a private repository needs a token in {})'
                                  .format(TOKEN_FILE))
            if e.code in (401, 403) and self.token:
                raise UpdateError('GitHub refused the token in {} ({})'.format(TOKEN_FILE, e.code))
            if e.code == 404:
                raise UpdateError('no release found')
            raise UpdateError('GitHub answered {}'.format(e.code))
        except (urllib.error.URLError, OSError) as e:
            raise UpdateError('no connection to GitHub ({})'.format(getattr(e, 'reason', e)))

    def latest_release(self):
        with self._request('{}/repos/{}/releases/latest'.format(API_URL, self.repo),
                           'application/vnd.github+json') as response:
            try:
                return json.loads(response.read(2 * 1024 * 1024).decode('utf-8'))
            except ValueError:
                raise UpdateError('GitHub sent an unreadable answer')

    def download(self, asset, dest, limit=MAX_DOWNLOAD):
        # The API address works for public and private repositories alike
        size = 0
        with self._request(asset['url'], 'application/octet-stream') as response, \
                open(dest, 'wb') as out_file:
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise UpdateError('the download is larger than expected')
                out_file.write(chunk)


def pick_assets(release):
    # The release workflow attaches weatherbox-<version>.tar.gz and weatherbox-<version>.tar.gz.sha256
    version = clean_version(release.get('tag_name'))
    name = '{}{}.tar.gz'.format(ASSET_PREFIX, version)
    assets = {a.get('name'): a for a in release.get('assets') or []}
    if name not in assets or name + '.sha256' not in assets:
        raise UpdateError('release {} has no {} with its .sha256 file yet'.format(version, name))
    return version, assets[name], assets[name + '.sha256']


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as in_file:
        for chunk in iter(lambda: in_file.read(64 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def expected_sha256(path):
    with open(path, 'r') as in_file:
        words = in_file.read().split()
    if not words or not re.match(r'^[0-9a-fA-F]{64}$', words[0]):
        raise UpdateError('the checksum file is not readable')
    return words[0].lower()


def safe_extract(archive, dest):
    # Only plain files and folders inside dest; no links, devices or paths that climb out
    root = os.path.realpath(dest)
    with tarfile.open(archive, 'r:gz') as tar:
        members = tar.getmembers()
        for member in members:
            target = os.path.realpath(os.path.join(root, member.name))
            if not (member.isfile() or member.isdir()):
                raise UpdateError('the archive holds something other than files: ' + member.name)
            if os.path.isabs(member.name) or not (target == root or target.startswith(root + os.sep)):
                raise UpdateError('the archive holds a path outside its folder: ' + member.name)
        if hasattr(tarfile, 'data_filter'):
            tar.extractall(root, members=members, filter='data')
        else:  # Python before 3.11.4; the checks above already cover what the filter would
            tar.extractall(root, members=members)
    tops = {m.name.split('/')[0] for m in members if m.name.strip('/')}
    if len(tops) != 1:
        raise UpdateError('the archive should hold exactly one folder')
    top = os.path.join(root, tops.pop())
    if not os.path.isfile(os.path.join(top, 'install.sh')):
        raise UpdateError('the archive has no install.sh')
    return top


# ---------------------------------------------------------------------------------------------
# Installed releases

def current_release(install_dir=None):
    # The folder 'current' points to, or None for an install made before releases/
    link = os.path.join(install_dir or INSTALL_DIR, 'current')
    if not os.path.islink(link):
        return None
    return os.path.realpath(link)


def release_version(release_dir):
    # __version__ as written in the release's own package, without importing it
    try:
        with open(os.path.join(release_dir, 'epaper_station', '__init__.py'), 'r') as in_file:
            match = re.search(r"^__version__ = '([^']*)'", in_file.read(), re.M)
        return match.group(1) if match else 'dev'
    except OSError:
        return 'dev'


def switch_to(release_dir, install_dir=None):
    # Atomic: rename a fresh symlink over 'current'
    install_dir = install_dir or INSTALL_DIR
    tmp_link = os.path.join(install_dir, '.current.tmp')
    if os.path.lexists(tmp_link):
        os.unlink(tmp_link)
    os.symlink(os.path.relpath(release_dir, install_dir), tmp_link)
    os.replace(tmp_link, os.path.join(install_dir, 'current'))


# ---------------------------------------------------------------------------------------------
# Health check: the service is up, its web page answers and the new code imports

def http_ok(url='http://127.0.0.1/login'):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (urllib.error.URLError, OSError):
        return False


def selftest_ok(install_dir=None, expected_version=None):
    # Run the installed code in a fresh process, from the folder the service uses
    try:
        result = subprocess.run([sys.executable, '-m', 'epaper_station.updater', 'selftest'],
                                cwd=install_dir or INSTALL_DIR, capture_output=True, text=True,
                                timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        log.warning('Self-test of the new version failed: %s', result.stderr.strip()[-500:])
        return False
    return expected_version is None or result.stdout.strip() == expected_version


def service_active(name='epaper-station.service'):
    try:
        return subprocess.run(['systemctl', 'is-active', '--quiet', name], timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def healthy(expected_version, clock=time.monotonic, sleep=time.sleep, check_http=http_ok,
            check_service=service_active, check_selftest=selftest_ok):
    if not check_selftest(expected_version=expected_version):
        return False
    deadline = clock() + HEALTH_TIMEOUT
    while not (check_service() and check_http()):
        if clock() >= deadline:
            return False
        sleep(5)
    sleep(HEALTH_SETTLE)
    return check_service() and check_http()


# ---------------------------------------------------------------------------------------------
# The update itself

def run_script(args, timeout=INSTALL_TIMEOUT):
    log.info('Running %s', ' '.join(args))
    try:
        result = subprocess.run(['bash'] + args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        log.error('%s took longer than %d minutes', args[0], timeout // 60)
        return False
    if result.returncode != 0:
        log.error('%s failed (%d): %s', args[0], result.returncode,
                  (result.stderr or result.stdout).strip()[-2000:])
    return result.returncode == 0


class Updater:
    def __init__(self, github=None, cfg=None, install_dir=None, work_dir=None, run=run_script,
                 is_healthy=healthy, now=time.time):
        self.cfg = cfg if cfg is not None else settings.load()
        self.github = github
        self.install_dir = install_dir or INSTALL_DIR
        self.work_dir = work_dir or os.path.join(DATA_DIR, 'update')
        self.run = run
        self.is_healthy = is_healthy
        self.now = now

    def _github(self):
        if self.github is None:
            self.github = GitHub(self.cfg.get('update_repo'), read_token())
        return self.github

    def installed_version(self):
        current = current_release(self.install_dir)
        return release_version(current) if current else __version__

    def check(self):
        # -> (version, archive asset, checksum asset) when a newer release is waiting, else None
        release = self._github().latest_release()
        version, archive, checksum = pick_assets(release)
        installed = self.installed_version()
        if parse_version(version) <= parse_version(installed):
            return None
        return version, archive, checksum

    def update(self, force=False):
        # Returns the status it recorded. One run at a time: the nightly timer, the Status
        # page button and tools/update-all.sh can overlap.
        with open(runtime_state.lock_file('update.lock'), 'w') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                log.info('Another update is already running')
                return read_status()
            return self._update(force)

    def _update(self, force):
        if not self.cfg.get('auto_update', True) and not force:
            return write_status(result='disabled', time=self.now())
        try:
            found = self.check()
        except UpdateError as e:
            log.warning("Couldn't check for updates: %s", e)
            return write_status(result='error', message=str(e), time=self.now())
        if found is None:
            return write_status(result='up_to_date', version=self.installed_version(),
                                message='', time=self.now())
        version, archive, checksum = found
        if version == read_status().get('failed_version') and not force:
            # This one already failed here; wait for the next release instead of retrying nightly
            log.info('Skipping version %s, which failed before', version)
            return write_status(result='rolled_back', time=self.now())
        try:
            return self.install(version, archive, checksum)
        except UpdateError as e:
            log.error('Update to %s failed: %s', version, e)
            return write_status(result='error', message=str(e), time=self.now())

    def install(self, version, archive, checksum):
        previous = current_release(self.install_dir)
        shutil.rmtree(self.work_dir, ignore_errors=True)
        os.makedirs(self.work_dir, mode=0o700)
        try:
            archive_path = os.path.join(self.work_dir, archive['name'])
            sum_path = archive_path + '.sha256'
            log.info('Downloading version %s', version)
            self._github().download(archive, archive_path)
            self._github().download(checksum, sum_path, limit=4096)
            if sha256_of(archive_path) != expected_sha256(sum_path):
                raise UpdateError('the download is damaged (checksum mismatch)')
            source = safe_extract(archive_path, os.path.join(self.work_dir, 'src'))
            if release_version(source) != version:
                raise UpdateError('the archive is version {}, not {}'
                                  .format(release_version(source), version))

            ok = self.run([os.path.join(source, 'install.sh'), '--update'])
            if ok and self.is_healthy(version):
                log.info('Updated to version %s', version)
                return write_status(result='updated', version=version, failed_version='',
                                    message='', time=self.now())

            log.error('Version %s is not healthy; going back', version)
            self.rollback(previous)
            return write_status(result='rolled_back', failed_version=version,
                                version=self.installed_version(), time=self.now())
        finally:
            shutil.rmtree(self.work_dir, ignore_errors=True)

    def rollback(self, previous):
        if not previous or not os.path.isdir(previous):
            log.error('There is no previous version to go back to')
            return False
        # The old release's installer puts back its own service files, cron job and timer
        if self.run([os.path.join(previous, 'install.sh'), '--activate'], timeout=300):
            return True
        log.error('The previous installer failed; switching the link by hand')
        switch_to(previous, self.install_dir)
        subprocess.run(['systemctl', 'restart', 'epaper-station.service'], timeout=120)
        return True


def previous_release(install_dir=None):
    # The newest release folder that isn't the current one
    install_dir = install_dir or INSTALL_DIR
    releases = os.path.join(install_dir, 'releases')
    current = current_release(install_dir)
    try:
        names = [n for n in os.listdir(releases) if not n.startswith('.') and
                 os.path.isdir(os.path.join(releases, n))]
    except OSError:
        return None
    others = [os.path.join(releases, n) for n in names
              if os.path.realpath(os.path.join(releases, n)) != current]
    return max(others, key=os.path.getmtime) if others else None


def selftest():
    # Imports everything the service and the cron job load; prints the version
    from . import manager, render, webapp  # noqa: F401
    print(__version__)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s')
    parser = argparse.ArgumentParser(prog='python3 -m epaper_station.updater',
                                     description='Updates the station from GitHub releases.')
    sub = parser.add_subparsers(dest='command', required=True)
    run_p = sub.add_parser('run', help='check for a new release and install it')
    run_p.add_argument('--force', action='store_true',
                       help='update even if automatic updates are off or this version failed before')
    sub.add_parser('check', help='only say whether a newer release exists')
    sub.add_parser('status', help='show the installed version and the last update result')
    sub.add_parser('rollback', help='go back to the previous installed version')
    sub.add_parser('selftest', help='import the installed code and print its version (health check)')
    args = parser.parse_args(argv)

    if args.command == 'selftest':
        selftest()
        return 0
    if args.command == 'status':
        print('Installed version: {}'.format(Updater(cfg={}).installed_version()))
        print('Last update: {}'.format(describe_status()))
        return 0
    if args.command == 'rollback':
        previous = previous_release()
        if not previous:
            print('There is no previous version to go back to.')
            return 1
        print('Going back to {}'.format(os.path.basename(previous)))
        return 0 if Updater(cfg={}).rollback(previous) else 1
    updater = Updater()
    if args.command == 'check':
        try:
            found = updater.check()
        except UpdateError as e:
            print("Couldn't check: {}".format(e))
            return 1
        print('Version {} is available.'.format(found[0]) if found else
              'Up to date (version {}).'.format(updater.installed_version()))
        return 0
    status = updater.update(force=args.force)
    print(describe_status(status))
    return 1 if status.get('result') in ('error', 'rolled_back') else 0


if __name__ == '__main__':
    sys.exit(main())
