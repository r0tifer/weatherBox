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
DHT_GPIO=7       # DHT22 data pin (BCM); shared with SPI CE1
BUTTON_GPIO=17   # force-hotspot button (BCM)

APT_PACKAGES=(
    python3-flask python3-waitress python3-gpiozero python3-lgpio python3-serial
    python3-rpi.gpio python3-pip python3-dev build-essential
    network-manager dnsmasq-base iw rfkill avahi-daemon cron
)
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
        *"Raspberry Pi 5"*) warn "This installer is written for the Pi 3. On a Pi 5 the GPIO 14/15 UART also needs dtparam=uart0=on in config.txt." ;;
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
# Boot configuration: free the PL011 UART on GPIO 14/15 for the display

backup_once() {
    local file=$1 done_file
    for done_file in "${BACKED_UP[@]}"; do
        [ "$done_file" = "$file" ] && return 0
    done
    cp -p "$file" "$file.epaper-bak-$(date +%Y%m%d-%H%M%S)"
    BACKED_UP+=("$file")
}

configure_boot() {
    local dir=$1
    local cmdline="$dir/cmdline.txt" config="$dir/config.txt"
    local add=()

    [ -f "$cmdline" ] || die "$cmdline not found."
    [ -f "$config" ] || die "$config not found."

    # The serial login console would talk over the display's pins
    if grep -qE 'console=(serial0|ttyAMA0|ttyS0),[0-9]+' "$cmdline"; then
        backup_once "$cmdline"
        sed -i -E -e 's/console=(serial0|ttyAMA0|ttyS0),[0-9]+//g' -e 's/ +/ /g' \
            -e 's/^ //' -e 's/ $//' "$cmdline"
        say "Removed the serial console from $cmdline"
        BOOT_CHANGED=1
    fi

    if grep -qE '^[[:space:]]*enable_uart=0' "$config"; then
        backup_once "$config"
        sed -i -E 's/^([[:space:]]*)enable_uart=0/\1enable_uart=1/' "$config"
        say "Changed enable_uart=0 to enable_uart=1"
        BOOT_CHANGED=1
    fi
    grep -qE '^[[:space:]]*enable_uart=1' "$config" || add+=("enable_uart=1")

    # Bluetooth owns the full UART (ttyAMA0) unless it is disabled; WiFi is not affected
    grep -qE '^[[:space:]]*dtoverlay=(pi3-)?disable-bt' "$config" || add+=("dtoverlay=disable-bt")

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

    if grep -qE '^[[:space:]]*dtparam=spi=on' "$config"; then
        warn "SPI is enabled in $config. GPIO $DHT_GPIO (the DHT22 data pin) is SPI CE1, so indoor readings will fail. Remove dtparam=spi=on unless another device needs it."
    fi
}

disable_serial_users() {
    # Bluetooth's UART helper and any serial login prompts would hold the display's port
    local unit
    for unit in hciuart.service serial-getty@ttyAMA0.service serial-getty@serial0.service; do
        systemctl disable --now "$unit" >/dev/null 2>&1 || true  # missing units are fine
    done
}

# ---------------------------------------------------------------------------------------------
# Software

install_packages() {
    say "Installing packages"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y "${APT_PACKAGES[@]}"

    if ! python3 -c 'import Adafruit_DHT' 2>/dev/null; then
        say "Installing Adafruit_DHT"
        pip3 install --break-system-packages Adafruit_DHT || \
            warn "Adafruit_DHT failed to install; the indoor reading will show 'Sensor error'."
    fi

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
        if [ ! -e /dev/ttyAMA0 ]; then
            warn "/dev/ttyAMA0 does not exist; the display can't be reached."
        elif [ -e /proc/device-tree/soc/serial@7e201000/status ] && \
                [ "$(tr -d '\0' < /proc/device-tree/soc/serial@7e201000/status)" != "okay" ]; then
            warn "The PL011 UART is not enabled; the display can't be reached."
        fi
        if ! (cd "$INSTALL_DIR" && timeout 60 python3 -m epaper_station.render); then
            warn "The first screen refresh failed. Run: cd $INSTALL_DIR && sudo python3 -m epaper_station.render"
        fi
    fi
}

summary() {
    local reboot_requested=$1
    echo ""
    say "Installed."
    echo "    Hotspot name:      $(setting hotspot_ssid)"
    echo "    Hotspot password:  $(setting hotspot_psk)  (also your first admin login)"
    echo "    Web page:          http://$(hostname).local/"
    echo "    Button:            GPIO $BUTTON_GPIO (pin 11) to GND, hold 5 seconds"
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
            say "Boot configuration changed. Reboot to enable the display: sudo reboot"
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
    disable_serial_users
    install_app "$src"
    install_system_files "$src"
    verify
    summary "$reboot_requested"
}

# Only run when executed, so the tests can source this file and call single functions
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
