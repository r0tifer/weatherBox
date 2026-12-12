#!/bin/bash
# One-line installer for the weatherBox station. On the Pi, run:
#
#   curl -fsSL https://github.com/r0tifer/weatherBox/releases/latest/download/get.sh | sudo bash
#
# It downloads only the station software from the latest GitHub release (about 50 KB, not the
# whole repository), checks it against the release's .sha256 file, and runs its install.sh.
# Safe to run again: it updates the station and keeps its settings.
#
# Options go after "bash -s --":
#   curl -fsSL .../get.sh | sudo bash -s -- --tailscale
#
#   --version v1.2.0   install this release instead of the latest
#   anything else      passed on to install.sh (--reboot, --tailscale)
#
# A personal.json in the folder you run this from is installed with the station.
# For a private repository, put a read-only token in /etc/epaper_clock/github-token, or run
#   curl ... | sudo GITHUB_TOKEN=github_pat_... bash
#
# Everything is inside main(), so a half-downloaded copy of this script does nothing.

main() {
    set -euo pipefail

    local repo=${WEATHERBOX_REPO:-r0tifer/weatherBox}
    local api=https://api.github.com
    local token_file=/etc/epaper_clock/github-token
    local token=${GITHUB_TOKEN:-} version='' args=() work release_json tag name

    say()  { echo "==> $*"; }
    die()  { echo "ERROR: $*" >&2; exit 1; }

    while [ $# -gt 0 ]; do
        case "$1" in
            --version) [ $# -ge 2 ] || die "--version needs a tag, such as v1.2.0"; version=$2; shift 2 ;;
            --version=*) version=${1#--version=}; shift ;;
            -h|--help) echo "Usage: get.sh [--version v1.2.0] [--reboot] [--tailscale]"; exit 0 ;;
            *) args+=("$1"); shift ;;
        esac
    done

    [ "$(id -u)" -eq 0 ] || die "Run this with sudo: curl -fsSL <link> | sudo bash"
    command -v curl >/dev/null || die "curl is missing: sudo apt-get install -y curl"
    command -v python3 >/dev/null || die "python3 is missing: sudo apt-get install -y python3"
    if [ -z "$token" ] && [ -r "$token_file" ]; then
        token=$(tr -d '[:space:]' < "$token_file")
    fi

    gh_get() {
        # $1 url, $2 Accept header, $3 output file. The token is only sent to api.github.com:
        # curl drops the Authorization header when the download redirects to another host.
        local headers=(-H "Accept: $2" -H "X-GitHub-Api-Version: 2022-11-28" -A weatherbox-get)
        [ -n "$token" ] && headers+=(-H "Authorization: Bearer $token")
        curl -fsSL --retry 3 --connect-timeout 20 "${headers[@]}" -o "$3" "$1"
    }

    work=$(mktemp -d /tmp/weatherbox-get.XXXXXX)
    # shellcheck disable=SC2064  # expand now: $work is local and gone when the trap runs
    trap "rm -rf '$work'" EXIT

    if [ -n "$version" ]; then
        tag="v${version#v}"
        say "Looking up release $tag of $repo"
        url="$api/repos/$repo/releases/tags/$tag"
    else
        say "Looking up the latest release of $repo"
        url="$api/repos/$repo/releases/latest"
    fi
    release_json="$work/release.json"
    if ! gh_get "$url" application/vnd.github+json "$release_json"; then
        if [ -z "$token" ]; then
            die "No release found. If the repository is private, see the token note at the top of get.sh."
        fi
        die "No release found, or GitHub refused the token."
    fi

    # Prints: tag, archive name, archive url, checksum url (one per line)
    local info
    info=$(python3 - "$release_json" <<'PY'
import json, sys
release = json.load(open(sys.argv[1]))
tag = release.get('tag_name') or ''
name = 'weatherbox-{}.tar.gz'.format(tag[1:] if tag[:1] in 'vV' else tag)
assets = {a.get('name'): a.get('url') for a in release.get('assets') or []}
if name not in assets or name + '.sha256' not in assets:
    sys.exit('Release {} has no {} yet (the release workflow may still be running).'.format(tag, name))
print(tag, name, assets[name], assets[name + '.sha256'], sep='\n')
PY
    ) || die "Could not read the release."
    { read -r tag; read -r name; read -r archive_url; read -r sum_url; } <<< "$info"

    say "Downloading $name"
    gh_get "$archive_url" application/octet-stream "$work/$name" || die "Download failed."
    gh_get "$sum_url" application/octet-stream "$work/$name.sha256" || die "Download failed."
    (cd "$work" && sha256sum --quiet -c "$name.sha256") || die "The download is damaged (checksum mismatch). Try again."

    mkdir "$work/src"
    tar -xzf "$work/$name" -C "$work/src" --no-same-owner
    local top
    top=$(find "$work/src" -mindepth 1 -maxdepth 1 -type d | head -n 1)
    [ -n "$top" ] && [ -x "$top/install.sh" ] || die "The release archive has no install.sh."

    if [ -f "$PWD/personal.json" ]; then
        say "Including personal.json from $PWD"
        cp "$PWD/personal.json" "$top/personal.json"
    fi

    say "Installing weatherBox $tag"
    # The script itself may be arriving on stdin, so install.sh gets the terminal (or nothing)
    if (: < /dev/tty) 2>/dev/null; then
        "$top/install.sh" "${args[@]+"${args[@]}"}" < /dev/tty
    else
        "$top/install.sh" "${args[@]+"${args[@]}"}" < /dev/null
    fi
}

main "$@"
