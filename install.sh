#!/bin/bash
# Installs or updates the e-paper weather station on Raspberry Pi OS Bookworm or newer.
# Run from this folder:  sudo ./install.sh [--reboot]
#
# Safe to run again for updates: settings in /opt/epaper_clock/config.json are kept, and boot
# configuration is only changed (with a backup) when something is missing.
#
#   --reboot   reboot automatically at the end if the boot configuration changed

INSTALL_DIR=/opt/epaper_clock
LOG_FILE=/var/log/epaper_clock_install.log
SERVICE=epaper-station.service
SENSORS_FOUND=
BUTTON_GPIO=27   # force-hotspot button (BCM), physical pin 13

APT_PACKAGES=(
    python3-flask python3-waitress python3-gpiozero python3-lgpio python3-pil
    python3-spidev python3-smbus2 fonts-dejavu-core i2c-tools
    network-manager dnsmasq-base iw rfkill avahi-daemon cron
)
MODULES_FILE=/etc/modules-load.d/epaper_clock.conf
PACKAGE=epaper_station

BOOT_CHANGED=0
WARNINGS=()
BACKED_UP=()

say()  { echo "==> $*"; }
warn() { echo "WARNING: $*" >&2; WARNINGS+=("$*"); }
die()  { echo "ERROR: $*" >&2; exit 1; }

# ---------------------------------------------------------------------------------------------
# Checks

check_system() {
    [ "$(id -u)" -eq 0 ] || die "Run this script with sudo."

    # shellcheck disable=SC1091
    . /etc/os-release
    if [ "${ID:-}" != "debian" ] && [ "${ID:-}" != "raspbian" ] || [ "${VERSION_ID%%.*}" -lt 12 ]; then
        die "This needs Raspberry Pi OS Bookworm (12) or newer; found ${PRETTY_NAME:-unknown}."
    fi

    local model
    model=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo unknown)
    say "Device: $model"
    case "$model" in
        *"Raspberry Pi 5"*) warn "This installer is written for the Pi 3B; the display driver has not been tried on a Pi 5." ;;
        *"Raspberry Pi"*) ;;
        *) warn "This does not look like a Raspberry Pi; boot configuration may not apply." ;;
    esac
}

boot_dir() {
    if [ -f /boot/firmware/config.txt ]; then
        echo /boot/firmware
    else
        echo /boot
    fi
}

# ---------------------------------------------------------------------------------------------
# Boot configuration: SPI for the 7.5" display, I2C for the sensors

backup_once() {
    local file=$1 done_file
    for done_file in "${BACKED_UP[@]}"; do
        [ "$done_file" = "$file" ] && return 0
    done
    cp -p "$file" "$file.epaper-bak-$(date +%Y%m%d-%H%M%S)"
    BACKED_UP+=("$file")
}

configure_boot() {
    # Lines an older (4.3" UART display) install added are left alone; they are harmless
    local dir=$1
    local config="$dir/config.txt"
    local add=() param

    [ -f "$config" ] || die "$config not found."

    for param in spi i2c_arm; do
        if grep -qE "^[[:space:]]*dtparam=$param=off" "$config"; then
            backup_once "$config"
            sed -i -E "s/^([[:space:]]*)dtparam=$param=off/\1dtparam=$param=on/" "$config"
            say "Changed dtparam=$param=off to dtparam=$param=on"
            BOOT_CHANGED=1
        fi
        grep -qE "^[[:space:]]*dtparam=$param=on" "$config" || add+=("dtparam=$param=on")
    done

    if [ ${#add[@]} -gt 0 ]; then
        backup_once "$config"
        # [all] makes sure the lines don't land inside a model-specific section like [pi4]
        {
            echo ""
            echo "[all]"
            echo "# Added by the epaper_clock installer"
            printf '%s\n' "${add[@]}"
        } >> "$config"
        say "Added to $config: ${add[*]}"
        BOOT_CHANGED=1
    fi
}

load_i2c_module() {
    # /dev/i2c-1 only appears with the i2c-dev module loaded (raspi-config does the same)
    if [ ! -f "$MODULES_FILE" ]; then
        echo "i2c-dev" > "$MODULES_FILE"
    fi
    modprobe i2c-dev 2>/dev/null || true
}

# ---------------------------------------------------------------------------------------------
# Software

install_packages() {
    say "Installing packages"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y "${APT_PACKAGES[@]}"

    systemctl enable --now NetworkManager avahi-daemon cron >/dev/null
    systemctl is-active --quiet NetworkManager || die "NetworkManager is not running."
}

install_app() {
    local src=$1 f
    say "Copying the station to $INSTALL_DIR"
    mkdir -p "$INSTALL_DIR"
    # Replace the package entirely so files removed from the project don't linger
    rm -rf "${INSTALL_DIR:?}/$PACKAGE"
    cp -r "$src/$PACKAGE" "$INSTALL_DIR/"
    find "$INSTALL_DIR/$PACKAGE" -name __pycache__ -prune -exec rm -rf {} +
    find "$INSTALL_DIR/$PACKAGE" -type d -exec chmod 755 {} +
    find "$INSTALL_DIR/$PACKAGE" -type f -exec chmod 644 {} +
    install -m 644 "$src/config.example.json" "$INSTALL_DIR/config.example.json"

    # Files from installs before the package layout
    for f in Waveshare_43inch_ePaper.py weather_time_render.py settings.py runtime_state.py \
             netctl.py network_monitor.py webapp.py station_manager.py geo_ip.py; do
        rm -f "$INSTALL_DIR/$f"
    done
    rm -rf "$INSTALL_DIR/templates" "$INSTALL_DIR/static" "$INSTALL_DIR/__pycache__"

    # Keep existing settings; carry over the old config files on first install
    for f in config.json geo_ip.json; do
        if [ -f "$src/$f" ] && [ ! -f "$INSTALL_DIR/$f" ]; then
            install -m 600 "$src/$f" "$INSTALL_DIR/$f"
        fi
    done
    [ -f "$INSTALL_DIR/config.json" ] && chmod 600 "$INSTALL_DIR/config.json"

    # Personal messages by date: the copy in this folder replaces the station's
    if [ -f "$src/personal.json" ]; then
        install -m 644 "$src/personal.json" "$INSTALL_DIR/personal.json"
    fi

    # Create the settings now (hotspot name/password, secrets) so nothing else races to do it
    station_python "from epaper_station import settings; settings.load()"
}

install_system_files() {
    local src=$1
    say "Installing the service, cron job and captive-portal DNS"
    mkdir -p /etc/NetworkManager/dnsmasq-shared.d
    install -m 644 "$src/deploy/captive-dns.conf" /etc/NetworkManager/dnsmasq-shared.d/epaper-captive.conf
    install -m 644 "$src/deploy/epaper-station.service" "/etc/systemd/system/$SERVICE"
    install -m 644 "$src/deploy/epaper_clock.cron" /etc/cron.d/epaper_clock

    systemctl daemon-reload
    systemctl enable "$SERVICE" >/dev/null
    systemctl restart "$SERVICE"
}

# ---------------------------------------------------------------------------------------------
# Checks after install

station_python() {
    # Run Python code with the installed package importable
    (cd "$INSTALL_DIR" && python3 -c "$1")
}

setting() {
    station_python "from epaper_station import settings; print(settings.load()['$1'])"
}

verify() {
    local i
    say "Checking the install"
    for i in $(seq 1 20); do
        if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1/login', timeout=2)" 2>/dev/null; then
            say "Web page is up"
            break
        fi
        [ "$i" -eq 20 ] && warn "The web page did not respond. Check: journalctl -u $SERVICE"
        sleep 1
    done

    if [ "$BOOT_CHANGED" -eq 0 ]; then
        [ -e /dev/spidev0.0 ] || warn "/dev/spidev0.0 does not exist; the display can't be reached."
        [ -e /dev/i2c-1 ] || warn "/dev/i2c-1 does not exist; the sensors can't be read."
        if ! (cd "$INSTALL_DIR" && timeout 90 python3 -m epaper_station.render); then
            warn "The first screen refresh failed. Run: cd $INSTALL_DIR && sudo python3 -m epaper_station.render"
        fi
        SENSORS_FOUND=$(sensors_found)
        case "$SENSORS_FOUND" in
            *BMP280*SCD41*) ;;
            *) warn "Indoor sensors found: ${SENSORS_FOUND:-none}. Expected BMP280 and SCD41; check the I2C wiring (i2cdetect -y 1 should show 0x62 and 0x77)." ;;
        esac
    fi
}

sensors_found() {
    # The service looks for the sensors when it starts; wait for its answer
    local i found
    for i in $(seq 1 20); do
        found=$(station_python "from epaper_station import runtime_state
f = runtime_state.read()['sensors_found']
print('waiting' if f is None else ', '.join(f))" 2>/dev/null)
        [ "$found" != "waiting" ] && break
        sleep 1
    done
    [ "$found" = "waiting" ] && found=""
    echo "$found"
}

summary() {
    local reboot_requested=$1
    echo ""
    say "Installed."
    echo "    Hotspot name:      $(setting hotspot_ssid)"
    echo "    Hotspot password:  $(setting hotspot_psk)  (also your first admin login)"
    echo "    Web page:          http://$(hostname).local/"
    echo "    Button:            GPIO $BUTTON_GPIO (pin 13) to GND (pin 14), hold 5 seconds"
    [ -n "$SENSORS_FOUND" ] && echo "    Indoor sensors:    $SENSORS_FOUND"
    echo "    Log of this run:   $LOG_FILE"
    if [ ${#WARNINGS[@]} -gt 0 ]; then
        echo ""
        printf 'WARNING: %s\n' "${WARNINGS[@]}"
    fi
    if [ "$BOOT_CHANGED" -eq 1 ]; then
        echo ""
        if [ "$reboot_requested" -eq 1 ]; then
            say "Boot configuration changed; rebooting in 10 seconds (Ctrl+C to cancel)."
            sleep 10
            systemctl reboot
        else
            say "Boot configuration changed. Reboot to enable the display and sensors: sudo reboot"
        fi
    fi
}

main() {
    set -euo pipefail
    local reboot_requested=0 src
    src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    for arg in "$@"; do
        case "$arg" in
            --reboot) reboot_requested=1 ;;
            -h|--help) sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
            *) die "Unknown option: $arg" ;;
        esac
    done

    check_system
    exec > >(tee -a "$LOG_FILE") 2>&1
    say "Install started $(date)"

    install_packages
    configure_boot "$(boot_dir)"
    load_i2c_module
    install_app "$src"
    install_system_files "$src"
    verify
    summary "$reboot_requested"
}

# Only run when executed, so the tests can source this file and call single functions
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
