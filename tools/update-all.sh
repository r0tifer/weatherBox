#!/bin/bash
# Tells every station to install the latest release now, instead of waiting for the night.
# Runs on your own computer and reaches the stations over Tailscale SSH (see docs/guide.md, "Remote help").
#
#   tools/update-all.sh                  every online station in your tailnet named weatherbox*
#   tools/update-all.sh host1 host2      only these stations
#   PREFIX=epaper tools/update-all.sh    stations whose name starts with something else
#
# Each station checks GitHub, installs the release if it is newer, checks itself and goes back
# to the old version if the new one doesn't start. Settings are never touched.

set -uo pipefail
PREFIX=${PREFIX:-weatherbox}

stations() {
    tailscale status --json | python3 -c '
import json, sys
prefix = sys.argv[1].lower()
for peer in (json.load(sys.stdin).get("Peer") or {}).values():
    name = peer.get("HostName", "")
    if peer.get("Online") and name.lower().startswith(prefix):
        print(name)' "$PREFIX"
}

if [ $# -gt 0 ]; then
    hosts=("$@")
else
    command -v tailscale >/dev/null || { echo "Install Tailscale on this computer first."; exit 1; }
    mapfile -t hosts < <(stations)
fi
[ ${#hosts[@]} -gt 0 ] || { echo "No online stations named $PREFIX* found. Name them on the command line."; exit 1; }

failed=0
for host in "${hosts[@]}"; do
    echo "=== $host"
    # The updater needs root; Tailscale SSH logs in as root when your tailnet policy allows it.
    # systemd-run keeps the update going if the connection drops halfway.
    if ! ssh -o ConnectTimeout=15 -o BatchMode=yes "root@$host" \
        'systemd-run --wait --pipe --collect --quiet -p WorkingDirectory=/opt/epaper_clock /usr/bin/python3 -m epaper_station.updater run --force
         cd /opt/epaper_clock && python3 -m epaper_station.updater status'; then
        echo "!!! $host: the update did not finish (see above)"
        failed=1
    fi
done
exit $failed
