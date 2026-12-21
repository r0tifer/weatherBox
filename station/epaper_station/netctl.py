# -*- coding:utf-8 -*-

# Thin wrapper around NetworkManager (nmcli) and a few system tools. Every command is run
# with an argument list (never through a shell), and WiFi passwords are only ever written to
# root-only NetworkManager keyfiles, never passed on a command line.

import os
import re
import socket
import subprocess
import uuid

CONNECTIONS_DIR = '/etc/NetworkManager/system-connections'
HOTSPOT_CON = 'epaper-hotspot'
HOTSPOT_IP = '10.42.0.1'
WIFI_CONNECTION_TYPE = '802-11-wireless'

# Security types offered for manually added networks
SECURITY_TYPES = {'wpa-psk': 'WPA/WPA2 Personal', 'sae': 'WPA3 Personal', 'none': 'Open (no password)'}


class NetError(Exception):
    pass


def _run(args, timeout=30, check=True):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NetError(str(e))
    if check and result.returncode != 0:
        raise NetError(result.stderr.strip() or '{} failed ({})'.format(args[0], result.returncode))
    return result


def _nmcli(*args, **kwargs):
    return _run(['nmcli'] + list(args), **kwargs).stdout


def split_terse(line):
    # nmcli -t separates fields with ':' and escapes literal ':' and '\' with a backslash
    fields = ['']
    chars = iter(line)
    for c in chars:
        if c == '\\':
            fields[-1] += next(chars, '')
        elif c == ':':
            fields.append('')
        else:
            fields[-1] += c
    return fields


def _terse_rows(*args):
    return [split_terse(line) for line in _nmcli('-t', *args).splitlines() if line]


# ---------------------------------------------------------------------------------------------
# Status

def _devices():
    return [{'device': row[0], 'type': row[1], 'state': row[2]}
            for row in _terse_rows('-f', 'DEVICE,TYPE,STATE', 'device') if len(row) >= 3]


def wifi_device():
    for device in _devices():
        if device['type'] == 'wifi':
            return device['device']
    return 'wlan0'


def ethernet_connected():
    return any(d['type'] == 'ethernet' and d['state'].startswith('connected') for d in _devices())


def active_wifi_connection():
    # Name of the active WiFi connection, or None. The hotspot counts as active here.
    for row in _terse_rows('-f', 'NAME,TYPE', 'connection', 'show', '--active'):
        if len(row) >= 2 and row[1] == WIFI_CONNECTION_TYPE:
            return row[0]
    return None


def wifi_connected():
    return active_wifi_connection() not in (None, HOTSPOT_CON)


def current_ip():
    # Prefer the wired address, then WiFi; the hotspot's own address is skipped
    devices = sorted((d for d in _devices() if d['type'] in ('ethernet', 'wifi')
                      and d['state'].startswith('connected')), key=lambda d: d['type'] != 'ethernet')
    for device in devices:
        for address in _nmcli('-g', 'IP4.ADDRESS', 'device', 'show', device['device']).split('|'):
            ip = address.strip().split('/')[0]
            if ip and ip != HOTSPOT_IP:
                return ip
    return ''


def hostname():
    return socket.gethostname()


# ---------------------------------------------------------------------------------------------
# Scanning and saved networks

def scan(rescan=True):
    rows = _terse_rows('-f', 'SSID,SIGNAL,SECURITY', 'device', 'wifi', 'list',
                       '--rescan', 'yes' if rescan else 'no')
    best = {}
    for row in rows:
        if len(row) < 3 or not row[0]:
            continue  # hidden networks have no SSID; they can be added manually
        ssid, security = row[0], row[2]
        signal = int(row[1]) if row[1].isdigit() else 0
        if ssid not in best or signal > best[ssid]['signal']:
            best[ssid] = {'ssid': ssid, 'signal': signal, 'security': security}
    return sorted(best.values(), key=lambda n: -n['signal'])


def security_from_scan(security):
    # Map nmcli's SECURITY column to a key-mgmt value; None means not supported
    flags = security.split()
    if not flags or flags == ['--']:
        return 'none'
    if '802.1X' in flags:
        return None
    if 'WPA1' in flags or 'WPA2' in flags:
        return 'wpa-psk'  # also covers WPA2/WPA3 transition networks
    if 'WPA3' in flags:
        return 'sae'
    return None


def saved_networks():
    networks = []
    for row in _terse_rows('-f', 'NAME,TYPE,AUTOCONNECT-PRIORITY,ACTIVE', 'connection', 'show'):
        if len(row) >= 4 and row[1] == WIFI_CONNECTION_TYPE and row[0] != HOTSPOT_CON:
            priority = int(row[2]) if row[2].lstrip('-').isdigit() else 0
            networks.append({'name': row[0], 'priority': priority, 'active': row[3] == 'yes'})
    return sorted(networks, key=lambda n: (-n['priority'], n['name'].lower()))


def validate_network(ssid, psk, security):
    if not ssid or len(ssid.encode('utf-8')) > 32:
        raise ValueError('The network name must be 1 to 32 characters.')
    if ssid == HOTSPOT_CON:
        raise ValueError('That name is reserved for the station hotspot.')
    if security not in SECURITY_TYPES:
        raise ValueError('Unsupported security type.')
    if security != 'none':
        hex_key = len(psk) == 64 and re.fullmatch(r'[0-9a-fA-F]+', psk)
        if not (8 <= len(psk) <= 63 or hex_key):
            raise ValueError('The WiFi password must be 8 to 63 characters.')
        if any(ord(c) < 32 for c in psk):
            raise ValueError('The WiFi password contains invalid characters.')


def _keyfile_string(value):
    # GKeyFile string escaping (NetworkManager keyfiles are GKeyFiles)
    value = (value.replace('\\', '\\\\').replace('\n', '\\n')
             .replace('\t', '\\t').replace('\r', '\\r'))
    if value.startswith(' '):
        value = '\\s' + value[1:]
    return value


def _keyfile_ssid(ssid):
    # Written as a byte list so any character in an SSID round-trips safely
    return ''.join(str(b) + ';' for b in ssid.encode('utf-8'))


def _keyfile_path(name):
    slug = re.sub(r'[^A-Za-z0-9_-]', '_', name)[:40]
    return os.path.join(CONNECTIONS_DIR, 'epaper-{}-{}.nmconnection'.format(
        slug, uuid.uuid5(uuid.NAMESPACE_DNS, name).hex[:8]))


def _write_keyfile(path, sections):
    lines = []
    for section, values in sections:
        lines.append('[{}]'.format(section))
        lines.extend('{}={}'.format(k, v) for k, v in values)
        lines.append('')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as out_file:
        os.fchmod(out_file.fileno(), 0o600)  # NetworkManager ignores keyfiles readable by others
        out_file.write('\n'.join(lines))
        out_file.flush()
        os.fsync(out_file.fileno())  # a power cut must not leave an empty network file
    _nmcli('connection', 'load', path)


def add_network(ssid, psk, security='wpa-psk', hidden=False, priority=0):
    validate_network(ssid, psk, security)
    # Replace any existing connection with the same name so a new password takes effect
    _nmcli('connection', 'delete', 'id', ssid, check=False)

    connection = [('id', _keyfile_string(ssid)), ('uuid', str(uuid.uuid4())), ('type', 'wifi'),
                  ('autoconnect', 'true'), ('autoconnect-priority', str(int(priority)))]
    wifi = [('mode', 'infrastructure'), ('ssid', _keyfile_ssid(ssid))]
    if hidden:
        wifi.append(('hidden', 'true'))
    sections = [('connection', connection), ('wifi', wifi)]
    if security != 'none':
        sections.append(('wifi-security', [('key-mgmt', security), ('psk', _keyfile_string(psk))]))
    sections += [('ipv4', [('method', 'auto')]), ('ipv6', [('method', 'auto')])]
    _write_keyfile(_keyfile_path(ssid), sections)


def delete_network(name):
    if name == HOTSPOT_CON:
        raise ValueError('The station hotspot can not be removed.')
    _nmcli('connection', 'delete', 'id', name)


def forget_all_networks():
    # Every saved WiFi network except the station's own hotspot; Ethernet profiles are kept
    for network in saved_networks():
        delete_network(network['name'])


def set_priority(name, priority):
    _nmcli('connection', 'modify', 'id', name, 'connection.autoconnect-priority', str(int(priority)))


def activate(name, timeout=45):
    return _run(['nmcli', '--wait', str(timeout), 'connection', 'up', 'id', name],
                timeout=timeout + 15, check=False).returncode == 0


def _saved_ssid(name):
    # (ssid, hidden) of a saved WiFi connection; ssid is None when nmcli can't say
    rows = _terse_rows('-f', '802-11-wireless.ssid,802-11-wireless.hidden', 'connection', 'show',
                       'id', name)
    values = {}
    for row in rows:
        if len(row) >= 2:
            values[row[0]] = row[1]
    return values.get('802-11-wireless.ssid') or None, values.get('802-11-wireless.hidden') == 'yes'


def connect_saved(timeout=45, visible=None):
    """Join the best saved network that is in range; True once WiFi is connected.

    Each saved network is brought up by name. "nmcli device connect" is not used: it treats
    the hotspot as an available connection (an access point needs no network in range), so
    after a WiFi outage it just restarted the hotspot and the station never rejoined."""
    if visible is None:
        try:
            visible = {n['ssid'] for n in scan(rescan=True)}
        except NetError:
            visible = set()
    for network in saved_networks():
        try:
            ssid, hidden = _saved_ssid(network['name'])
        except NetError:
            ssid, hidden = None, False
        if visible and ssid is not None and ssid not in visible and not hidden:
            continue  # out of range; with an empty or failed scan every network is tried
        if activate(network['name'], timeout) and wifi_connected():
            return True
    return False


# ---------------------------------------------------------------------------------------------
# Hotspot

def start_hotspot(ssid, psk):
    connection = [('id', HOTSPOT_CON), ('uuid', str(uuid.uuid5(uuid.NAMESPACE_DNS, HOTSPOT_CON))),
                  ('type', 'wifi'), ('interface-name', wifi_device()), ('autoconnect', 'false')]
    # pmf=1 turns off protected management frames, which the Pi's brcmfmac driver mishandles in AP mode
    security = [('key-mgmt', 'wpa-psk'), ('proto', 'rsn'), ('pairwise', 'ccmp'), ('group', 'ccmp'),
                ('pmf', '1'), ('psk', _keyfile_string(psk))]
    _write_keyfile(os.path.join(CONNECTIONS_DIR, HOTSPOT_CON + '.nmconnection'), [
        ('connection', connection),
        ('wifi', [('mode', 'ap'), ('band', 'bg'), ('ssid', _keyfile_ssid(ssid))]),
        ('wifi-security', security),
        ('ipv4', [('method', 'shared'), ('address1', HOTSPOT_IP + '/24')]),
        ('ipv6', [('method', 'disabled')]),
    ])
    _run(['nmcli', '--wait', '30', 'connection', 'up', 'id', HOTSPOT_CON], timeout=45)


def stop_hotspot():
    _nmcli('connection', 'down', 'id', HOTSPOT_CON, check=False)


def hotspot_clients():
    output = _run(['iw', 'dev', wifi_device(), 'station', 'dump'], check=False).stdout
    return sum(1 for line in output.splitlines() if line.startswith('Station '))


# ---------------------------------------------------------------------------------------------
# System settings

def set_wifi_country(country):
    if not re.fullmatch(r'[A-Z]{2}', country):
        raise ValueError('The WiFi country must be a two-letter code such as US.')
    _run(['raspi-config', 'nonint', 'do_wifi_country', country])
    _run(['rfkill', 'unblock', 'wifi'], check=False)


def list_timezones():
    try:
        return _run(['timedatectl', 'list-timezones']).stdout.split()
    except NetError:
        return []


def set_timezone(timezone):
    if timezone not in list_timezones():
        raise ValueError('Unknown time zone.')
    _run(['timedatectl', 'set-timezone', timezone])


def ntp_synced():
    try:
        return _run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value']).stdout.strip() == 'yes'
    except NetError:
        return True  # can't tell, so don't warn


def reboot():
    _run(['systemctl', 'reboot'], check=False)


def shutdown():
    _run(['systemctl', 'poweroff'], check=False)


def start_update():
    # Starts the updater in the background (systemd runs one at a time)
    _run(['systemctl', 'start', '--no-block', 'epaper-update.service'])
