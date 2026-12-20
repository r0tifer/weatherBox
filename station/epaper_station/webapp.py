# -*- coding:utf-8 -*-

# Management web app: WiFi setup wizard, saved networks, station settings and status.
# Served on port 80 by manager.py. Every page needs the admin login.

import hmac
import re
import secrets
import threading
import time

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import geocode, netctl, runtime_state, settings, updater

HOTSPOT_SUBNET = '10.42.0.'
LOGIN_ATTEMPTS = 5
LAST_CONNECT_SHOWN_FOR = 1800  # seconds the WiFi page keeps showing the last result
LOGIN_WINDOW = 300
MIN_ADMIN_PASSWORD = 8
PUBLIC_ENDPOINTS = ('login', 'static')
PASSWORD_CHANGE_ENDPOINTS = ('change_password', 'logout', 'static')


def create_app(monitor, render, net=netctl, settings_mod=settings, state_mod=runtime_state,
               geo=geocode, actions=None):
    if actions is None:
        from .station_actions import StationActions
        actions = StationActions(net, settings_mod, state_mod)
    app = Flask(__name__)
    app.secret_key = settings_mod.load()['secret_key']
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
    failed_logins = {}

    def from_hotspot():
        return (request.remote_addr or '').startswith(HOTSPOT_SUBNET)

    def csrf_token():
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(32)
        return session['csrf']

    app.jinja_env.globals['csrf_token'] = csrf_token

    @app.before_request
    def guard():
        state = state_mod.read()
        # Captive portal: phones probe random sites when they join; send them all to the wizard
        if state['mode'] == 'hotspot' and from_hotspot() and \
                request.host.split(':')[0] != netctl.HOTSPOT_IP:
            return redirect('http://{}/'.format(netctl.HOTSPOT_IP))

        if request.method == 'POST':
            token = request.form.get('csrf_token', '')
            expected = session.get('csrf', '')
            if not expected or not hmac.compare_digest(token, expected):
                abort(400, 'The form expired. Go back, reload the page and try again.')

        if request.endpoint in PUBLIC_ENDPOINTS:
            return None
        if not session.get('logged_in'):
            return redirect(url_for('login'))
        if session.get('must_change') and request.endpoint not in PASSWORD_CHANGE_ENDPOINTS:
            return redirect(url_for('change_password'))
        monitor.touch()
        return None

    # -- Login ---------------------------------------------------------------------------------

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            ip = request.remote_addr or ''
            now = time.time()
            attempts = [t for t in failed_logins.get(ip, []) if now - t < LOGIN_WINDOW]
            failed_logins[ip] = attempts
            if len(attempts) >= LOGIN_ATTEMPTS:
                flash('Too many failed attempts. Wait a few minutes and try again.', 'error')
                return render_template('login.html'), 429

            password = request.form.get('password', '')
            cfg = settings_mod.load()
            if cfg['admin_password_hash']:
                ok = check_password_hash(cfg['admin_password_hash'], password)
                must_change = False
            else:
                # Until an admin password is set, the hotspot password shown on the screen works
                ok = hmac.compare_digest(password, cfg['hotspot_psk'])
                must_change = True
            if ok:
                failed_logins.pop(ip, None)
                session.clear()
                session['logged_in'] = True
                session['must_change'] = must_change
                return redirect(url_for('index'))
            attempts.append(now)
            flash('Wrong password.', 'error')
        return render_template('login.html')

    @app.route('/logout', methods=['POST'])
    def logout():
        session.clear()
        return redirect(url_for('login'))

    @app.route('/password', methods=['GET', 'POST'])
    def change_password():
        if request.method == 'POST':
            password = request.form.get('password', '')
            if len(password) < MIN_ADMIN_PASSWORD:
                flash('Use at least {} characters.'.format(MIN_ADMIN_PASSWORD), 'error')
            elif password != request.form.get('confirm', ''):
                flash('The passwords do not match.', 'error')
            else:
                settings_mod.save(admin_password_hash=generate_password_hash(password))
                session['must_change'] = False
                flash('Admin password saved.', 'ok')
                return redirect(url_for('index'))
        return render_template('password.html', first_login=session.get('must_change'))

    # -- WiFi ----------------------------------------------------------------------------------

    @app.route('/')
    def index():
        # People on the hotspot are here to set up WiFi; people on the LAN want the status
        return redirect(url_for('wifi_wizard' if from_hotspot() else 'status'))

    def start_connect(ssid, password, security, hidden):
        try:
            net.validate_network(ssid, password, security)
        except ValueError as e:
            flash(str(e), 'error')
            return None
        monitor.connect(ssid, password, security, hidden)
        return render_template('connecting.html', ssid=ssid, from_hotspot=from_hotspot())

    @app.route('/wifi', methods=['GET', 'POST'])
    def wifi_wizard():
        state = state_mod.read()
        networks = state['scan_results']
        last = state['last_connect']
        if not last or time.time() - last.get('time', 0) > LAST_CONNECT_SHOWN_FOR:
            last = None
        if request.method == 'POST':
            ssid = request.form.get('ssid', '')
            network = next((n for n in networks if n['ssid'] == ssid), None)
            security = net.security_from_scan(network['security']) if network else 'wpa-psk'
            if security is None:
                flash('{} uses enterprise security, which is not supported.'.format(ssid), 'error')
            else:
                page = start_connect(ssid, request.form.get('password', ''), security, False)
                if page:
                    return page
        for network in networks:
            network['bars'] = min(4, network['signal'] // 25 + 1)
            network['open'] = net.security_from_scan(network['security']) == 'none'
        # Pre-select the network that just failed so trying again is one step
        selected = last['ssid'] if last and not last['ok'] else None
        if selected not in [n['ssid'] for n in networks]:
            selected = networks[0]['ssid'] if networks else None
        return render_template('wifi_wizard.html', networks=networks, from_hotspot=from_hotspot(),
                               last_connect=last, selected=selected)

    @app.route('/wifi/manual', methods=['GET', 'POST'])
    def wifi_manual():
        if request.method == 'POST':
            page = start_connect(request.form.get('ssid', ''), request.form.get('password', ''),
                                 request.form.get('security', 'wpa-psk'),
                                 request.form.get('hidden') == 'on')
            if page:
                return page
        return render_template('wifi_manual.html', security_types=net.SECURITY_TYPES)

    @app.route('/wifi/rescan', methods=['POST'])
    def wifi_rescan():
        monitor.rescan()
        if from_hotspot():
            flash('Scanning. The hotspot drops for about 15 seconds; reconnect to it and reload.',
                  'ok')
        else:
            flash('Scanning for networks. Reload in a few seconds.', 'ok')
        return redirect(url_for('wifi_wizard'))

    # -- Saved networks ------------------------------------------------------------------------

    @app.route('/networks')
    def networks():
        return render_template('networks.html', networks=net.saved_networks())

    @app.route('/networks/forget', methods=['POST'])
    def forget_network():
        name = request.form.get('name', '')
        try:
            net.delete_network(name)
            flash('Forgot {}.'.format(name), 'ok')
        except (ValueError, netctl.NetError) as e:
            flash(str(e), 'error')
        return redirect(url_for('networks'))

    @app.route('/networks/move', methods=['POST'])
    def move_network():
        # Reorder the list, then give every network a priority matching its new position
        names = [n['name'] for n in net.saved_networks()]
        name = request.form.get('name', '')
        if name in names:
            i = names.index(name)
            j = i - 1 if request.form.get('direction') == 'up' else i + 1
            if 0 <= j < len(names):
                names[i], names[j] = names[j], names[i]
                try:
                    for position, network_name in enumerate(names):
                        net.set_priority(network_name, (len(names) - position) * 10)
                except netctl.NetError as e:
                    flash(str(e), 'error')
        return redirect(url_for('networks'))

    # -- Station settings ----------------------------------------------------------------------

    @app.route('/settings/search', methods=['POST'])
    def search_location():
        session.pop('place_choices', None)
        query = request.form.get('town', '').strip()
        if len(query) < 2 or len(query) > 120:
            flash('Enter a town or city name (2 to 120 characters).', 'error')
        else:
            try:
                choices = geo.search(query)
                # Keep only the small selection payload in the signed cookie.
                session['place_choices'] = [
                    {k: p[k] for k in ('label', 'lat', 'lon', 'timezone')} for p in choices]
                session['place_search_time'] = time.time()
                if not choices:
                    flash('No towns found. Try adding a region or country.', 'error')
            except (OSError, ValueError):
                app.logger.exception('Town search failed')
                flash('Could not search for towns. Check the station has internet and try again.', 'error')
        return redirect(url_for('station_settings'))

    @app.route('/settings', methods=['GET', 'POST'])
    def station_settings():
        cfg = settings_mod.load()
        if request.method == 'POST':
            form = request.form
            updates = {'units': form.get('units', ''),
                       'wifi_country': form.get('wifi_country', '').strip().upper()}
            errors = []
            if updates['units'] not in ('imperial', 'metric'):
                errors.append('Choose °F or °C.')
            if not re.fullmatch(r'[A-Z]{2}', updates['wifi_country']):
                errors.append('Enter a two-letter WiFi country code, such as US.')
            place = None
            choice = form.get('place_choice', '')
            if choice:
                try:
                    choices = session.get('place_choices', [])
                    if not choice.isdecimal() or time.time() - session.get('place_search_time', 0) > 1800:
                        raise ValueError('Expired choice')
                    place = geocode.validate(choices[int(choice)])
                except (IndexError, KeyError, ValueError, TypeError):
                    errors.append('Search for your town again and choose a match.')
            if not errors:
                try:
                    if updates['wifi_country'] != cfg['wifi_country']:
                        net.set_wifi_country(updates['wifi_country'])
                    if place is not None:
                        settings_mod.apply_location(place, net, updates=updates)
                    else:
                        settings_mod.save(**updates)
                except (ValueError, OSError, netctl.NetError):
                    app.logger.exception('Settings change failed')
                    errors.append('Could not apply settings or set the time zone. Please try again.')
                else:
                    session.pop('place_choices', None)
                    render()
                    flash('Settings saved.', 'ok')
                    return redirect(url_for('station_settings'))
            for error in errors:
                flash(error, 'error')
            cfg = dict(cfg, **updates)
        return render_template('settings.html', cfg=cfg,
                               choices=session.get('place_choices', []))

    # -- Status and actions --------------------------------------------------------------------

    @app.route('/status')
    def status():
        state = state_mod.read()
        last_render = state['last_render']
        return render_template('status.html', state=state, cfg=settings_mod.load(),
                               hostname=net.hostname(), version=updater.Updater(cfg={}).installed_version(),
                               update_status=updater.describe_status(),
                               last_render=time.strftime('%Y-%m-%d %H:%M:%S',
                                                         time.localtime(last_render))
                               if last_render else 'never')

    @app.route('/action', methods=['POST'])
    def action():
        name = request.form.get('name')
        if name == 'refresh':
            render()
            flash('The display is refreshing.', 'ok')
        elif name == 'check_update':
            try:
                net.start_update()
                flash('Checking for updates. If there is one, the station installs it and '
                      'restarts in a few minutes.', 'ok')
            except netctl.NetError as e:
                flash("Couldn't start the update check: {}".format(e), 'error')
        elif name == 'force_hotspot':
            monitor.force_hotspot()
            flash('Starting the hotspot. It stays on for 15 minutes after the last page visit.',
                  'ok')
        elif name == 'reboot':
            # Delay so this response reaches the browser first
            threading.Timer(2, net.reboot).start()
            return render_template('message.html', title='Restarting',
                                   text='The station is restarting. Reload this page in about a '
                                        'minute.')
        elif name == 'shutdown':
            threading.Timer(2, actions.shutdown).start()
            return render_template('message.html', title='Shutting down',
                                   text='The station is shutting down. Once the screen says "Safe '
                                        'to unplug", wait 20 seconds, then unplug it.')
        elif name == 'factory_reset':
            threading.Timer(2, actions.factory_reset).start()
            return render_template('message.html', title='Factory reset',
                                   text='The station is forgetting its WiFi networks and settings, '
                                        'then restarting. In about two minutes it starts its WiFi '
                                        'setup hotspot, and the screen shows how to join it. Log '
                                        'in with the hotspot password.')
        elif name == 'gift':
            threading.Timer(2, actions.get_ready_to_gift,
                            [request.form.get('note', '')]).start()
            return render_template('message.html', title='Getting ready to gift',
                                   text='The station is forgetting its WiFi networks and '
                                        'settings, then shutting down. Once the screen says '
                                        '"Hello!", wait 20 seconds, then unplug it and wrap it. '
                                        'When it is plugged in again, it starts its WiFi setup '
                                        'hotspot.')
        else:
            abort(400)
        return redirect(url_for('status'))

    return app
