#!/bin/bash
# Collects a health report from a running station: power and heat, crashes and reboots, missed
# screen redraws, service errors, WiFi drops, sensor readings, SD card and memory. It only reads;
# nothing on the station is changed. Takes about 15 seconds.
#
#   sudo ./health-report.sh              last 7 days
#   sudo ./health-report.sh 2            last 2 days
#
# The report is printed and also saved to /tmp/weatherbox-health.txt for copying off the Pi.

set -uo pipefail

DAYS=${1:-7}
OUT=/tmp/weatherbox-health.txt
INSTALL_DIR=/opt/epaper_clock
DATA_DIR=/var/lib/epaper_clock
STATE=/run/epaper_clock/state.json
SINCE="$DAYS days ago"

if [ "$(id -u)" -ne 0 ]; then
    echo "Run it with sudo: sudo $0 $*" >&2
    exit 1
fi

section() { printf '\n=== %s ===\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }
# Last lines of a command's output, or "(none)" when it printed nothing
tail_or_none() { local n=$1; shift; local text; text=$("$@" 2>/dev/null | tail -n "$n"); echo "${text:-(none)}"; }

decode_throttled() {
    local value=$(( $1 )) bit names=(
        [0]="under-voltage NOW" [1]="ARM frequency capped NOW" [2]="throttled NOW"
        [3]="soft temperature limit NOW"
        [16]="under-voltage has happened" [17]="frequency capping has happened"
        [18]="throttling has happened" [19]="soft temperature limit has happened")
    if [ "$value" -eq 0 ]; then echo "  OK: no under-voltage or throttling since boot"; return; fi
    for bit in 0 1 2 3 16 17 18 19; do
        if (( value & (1 << bit) )); then echo "  ! ${names[$bit]}"; fi
    done
}

report() {
    echo "weatherBox health report"
    echo "Made:     $(date '+%a %d %b %Y %H:%M:%S %Z')   (covers the last $DAYS days)"
    echo "Host:     $(hostname)   $(tr -d '\0' </proc/device-tree/model 2>/dev/null)"
    echo "OS:       $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-?}")   kernel $(uname -r)"
    echo "Version:  $(readlink "$INSTALL_DIR/current" 2>/dev/null | sed 's|.*/||' || echo '?')"
    echo "Up since: $(uptime -s)   ($(uptime -p))"
    echo "Load:     $(cut -d' ' -f1-3 /proc/loadavg)"

    section "Power and temperature"
    if have vcgencmd; then
        local throttled
        throttled=$(vcgencmd get_throttled | cut -d= -f2)
        echo "get_throttled=$throttled"
        decode_throttled "$throttled"
        echo "CPU now:  $(vcgencmd measure_temp | cut -d= -f2)   core $(vcgencmd measure_volts core | cut -d= -f2)   clock $(( $(vcgencmd measure_clock arm | cut -d= -f2) / 1000000 )) MHz"
    else
        echo "vcgencmd not found"
    fi
    local temps=() i
    for i in 1 2 3 4 5 6; do
        temps+=("$(awk '{printf "%.1f", $1/1000}' /sys/class/thermal/thermal_zone0/temp)")
        [ "$i" -lt 6 ] && sleep 2
    done
    echo "CPU over 10 s (°C): ${temps[*]}"
    echo "Under-voltage / throttling messages in the kernel log since $SINCE:"
    tail_or_none 10 journalctl -k --since "$SINCE" --no-pager -o short \
        --grep 'voltage|throttl|over-?temp'

    section "Reboots and crashes"
    echo "Boots in the journal (newest last; a boot with no clean shutdown before it was a crash or power cut):"
    journalctl --list-boots --no-pager 2>/dev/null | tail -n 15
    echo
    echo "How each earlier boot ended (last line it logged):"
    local boot
    for boot in $(journalctl --list-boots --no-pager 2>/dev/null | awk 'NR>1 && $1 != "0" {print $1}' | tail -n 8); do
        printf '  boot %3s: ' "$boot"
        journalctl -b "$boot" -n 1 --no-pager -o short 2>/dev/null | tail -n 1 | cut -c1-150
    done
    echo
    echo "Kernel trouble since $SINCE (IRQ storms, oops, watchdog, out of memory, SD card errors):"
    tail_or_none 15 journalctl -k --since "$SINCE" --no-pager -o short --case-sensitive=false \
        --grep 'nobody cared|disabling IRQ|Oops|BUG:|call trace|soft lockup|hard LOCKUP|Out of memory|oom-kill|mmc0: .*(error|timeout)|I/O error|EXT4-fs (error|warning)|Read-only'
    echo "Watchdog: $(systemctl show -p RuntimeWatchdogUSec --value) runtime, /dev/watchdog $( [ -e /dev/watchdog ] && echo present || echo MISSING)"

    section "Screen redraws (cron runs the render every minute)"
    echo "Render runs per day (a full day is 1440):"
    journalctl -u cron --since "$SINCE" --no-pager -o short-iso 2>/dev/null \
        | grep 'epaper_station.render' | cut -c1-10 | sort | uniq -c | sed 's/^/  /'
    echo "Render errors logged since $SINCE: $(journalctl -t epaper-render --since "$SINCE" --no-pager -q -o cat 2>/dev/null | grep -c .)"
    echo "Most frequent render error lines:"
    tail_or_none 8 bash -c "journalctl -t epaper-render --since '$SINCE' --no-pager -q -o cat | grep -iE 'error|exception|traceback|failed' | sed -E 's/[0-9]+/N/g' | sort | uniq -c | sort -n"
    echo "Last render errors:"
    tail_or_none 8 journalctl -t epaper-render --since "$SINCE" --no-pager -q -o short
    if [ -r "$STATE" ]; then
        python3 - "$STATE" <<'EOF'
import json, sys, time
s = json.load(open(sys.argv[1]))
last = s.get('last_render')
print('Last redraw: %s ago, last error: %s' % (
    '%d s' % (time.time() - last) if last else 'never', s.get('last_error') or 'none'))
EOF
    fi

    section "Services"
    local unit
    for unit in epaper-station.service epaper-update.timer cron.service NetworkManager.service tailscaled.service; do
        printf '  %-24s %-9s' "$unit" "$(systemctl is-active "$unit" 2>/dev/null)"
        [ "${unit##*.}" = service ] && printf ' restarts=%s  since %s' \
            "$(systemctl show -p NRestarts --value "$unit")" \
            "$(systemctl show -p ActiveEnterTimestamp --value "$unit")"
        echo
    done
    echo "Failed units: $(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | tr '\n' ' ')"
    echo "Station service warnings/errors since $SINCE (count, message):"
    tail_or_none 12 bash -c "journalctl -u epaper-station --since '$SINCE' --no-pager -q -o cat -p warning | sed -E 's/[0-9]+/N/g' | sort | uniq -c | sort -n"
    echo "Station service warnings (latest):"
    tail_or_none 8 journalctl -u epaper-station --since "$SINCE" --no-pager -q -o short -p warning
    echo "Nightly update runs:"
    tail_or_none 6 bash -c "journalctl -u epaper-update.service --since '$SINCE' --no-pager -q -o short | grep -iE 'started|finished|installed|newest|up to date|failed|error|rollback'"

    section "Network"
    echo "WiFi:     $(iw dev wlan0 link 2>/dev/null | awk -F': ' '/SSID/{s=$2} /signal/{g=$2} /tx bitrate/{b=$2} END{print s"  signal "g"  tx "b}')"
    echo "Power save: $(iw wlan0 get power_save 2>/dev/null | cut -d: -f2)"
    echo "Address:  $(hostname -I)"
    local gw
    gw=$(ip route show default | awk '{print $3; exit}')
    echo "Ping gateway $gw: $(ping -c 5 -q "$gw" 2>/dev/null | tail -n 2 | tr '\n' ' ')"
    echo "Ping internet:    $(ping -c 3 -q 1.1.1.1 2>/dev/null | tail -n 1)"
    if [ -r "$STATE" ]; then
        python3 -c "import json,sys; s=json.load(open(sys.argv[1])); print('Station mode: %s  ssid=%s' % (s.get('mode'), s.get('ssid')))" "$STATE"
    fi
    echo "WiFi disconnects since $SINCE: $(journalctl -u NetworkManager --since "$SINCE" --no-pager -q -o cat 2>/dev/null | grep -cE 'wlan0.*state change: activated -> (deactivating|disconnected|failed|unavailable)')"
    echo "WiFi drops and hotspot starts (latest):"
    tail_or_none 10 bash -c "journalctl -u NetworkManager -u epaper-station --since '$SINCE' --no-pager -q -o short | grep -iE 'wlan0.*activated -> |hotspot|beacon loss|CTRL-EVENT-DISCONNECTED'"
    if have tailscale; then echo "Tailscale: $(tailscale status --self --peers=false 2>/dev/null | head -n 1)"; fi

    section "Indoor sensors and weather"
    if [ -r "$STATE" ]; then
        python3 - "$STATE" <<'EOF'
import json, sys, time
s = json.load(open(sys.argv[1]))
r = s.get('sensors') or {}
print('Found: %s' % ', '.join(s.get('sensors_found') or []) or 'none')
if r:
    t = r.get('temp_c')
    print('Now: temp %s °C (%s °F)  humidity %s %%  pressure %s hPa  CO2 %s ppm  (%s s old)' % (
        t, round(t * 9 / 5 + 32, 1) if t is not None else None, r.get('humidity'),
        r.get('pressure_hpa'), r.get('co2'), int(time.time() - r['time']) if r.get('time') else '?'))
print('Screen shows: %s' % (s.get('indoor'),))
EOF
    else
        echo "No runtime state at $STATE (is epaper-station running?)"
    fi
    if [ -r "$DATA_DIR/history.json" ]; then
        python3 - "$DATA_DIR/history.json" <<'EOF'
import json, sys, time
samples = json.load(open(sys.argv[1]))
print('History: %d samples over the last %.1f h' % (
    len(samples), (time.time() - min(s.get('time', time.time()) for s in samples)) / 3600 if samples else 0))
for key in ('indoor_c', 'outdoor_c', 'pressure_hpa'):
    vals = [s[key] for s in samples if isinstance(s.get(key), (int, float))]
    if vals:
        print('  %-13s min %.1f  max %.1f  latest %.1f' % (key, min(vals), max(vals), vals[-1]))
EOF
    fi
    if [ -r "$DATA_DIR/last_weather.json" ]; then
        python3 -c "import json,sys,time; d=json.load(open(sys.argv[1])); f=d.get('fetched'); print('Weather last fetched: %s' % ('%d min ago' % ((time.time()-f)/60) if f else '?'))" "$DATA_DIR/last_weather.json"
    fi
    echo "Sensor read failures since $SINCE: $(journalctl -u epaper-station --since "$SINCE" --no-pager -q -o cat 2>/dev/null | grep -cE '(BMP280|SCD41) read failed')"

    section "SD card, disk and memory"
    df -h / /boot/firmware 2>/dev/null | sed 's/^/  /'
    echo "Root mount options: $(findmnt -no OPTIONS /)"
    echo "Journal: $(journalctl --disk-usage 2>/dev/null | sed 's/.*take up //; s/ in the file system.//')   oldest entry $(journalctl --no-pager -q -o short-iso 2>/dev/null | head -n 1 | cut -c1-19)"
    free -m | sed 's/^/  /'
    echo "Biggest processes by memory:"
    ps -eo rss,etime,cmd --sort=-rss | head -n 5 | cut -c1-110 | sed 's/^/  /'
}

report 2>&1 | tee "$OUT"
echo
echo "Saved to $OUT"
