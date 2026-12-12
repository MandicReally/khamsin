#!/bin/sh
# Install Khamsin on a Raspberry Pi that already runs Klipper and Moonraker. Safe to run again.
#
#   ./install.sh [--data FOLDER] [--url URL]
#   ./install.sh --remove
#
#   --data FOLDER   Moonraker's data folder, if it is not ~/printer_data
#   --url URL       Moonraker's address, if it is not http://127.0.0.1:7125
#   --remove        Stop Khamsin from starting at boot
set -eu

cd "$(dirname -- "$0")"
data="$HOME/printer_data"
url=http://127.0.0.1:7125
remove=no
while [ $# -gt 0 ]; do
    case "$1" in
        --data) data=${2:?Give a folder after --data}; shift 2 ;;
        --url) url=${2:?Give an address after --url}; shift 2 ;;
        --remove) remove=yes; shift ;;
        -h|--help) sed -n '2,9s/^# \{0,1\}//p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1. Try ./install.sh --help" >&2; exit 2 ;;
    esac
done

step() { printf '\n== %s\n' "$1"; }
yes_to() {
    printf '%s (y/n) [y]: ' "$1"
    read -r answer || exit 1
    case "${answer:-y}" in [Yy]*) return 0 ;; *) return 1 ;; esac
}

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user, without sudo. It asks for your password when needed." >&2
    exit 1
fi

if [ "$remove" = yes ]; then
    sh deploy/install-autostart.sh --remove
    sh deploy/install-service.sh --remove
    echo "To remove the rest, delete [include khamsin.cfg] from printer.cfg and [update_manager khamsin] from moonraker.conf."
    exit 0
fi

if ! command -v apt-get >/dev/null || ! command -v python3 >/dev/null; then
    echo "Khamsin needs Raspberry Pi OS, or another Debian-based system with Python 3." >&2
    exit 1
fi

cat <<'WELCOME'
Khamsin: a touchscreen for Klipper ovens

This will:
  1. Connect to your oven and set up manual heat
  2. Install the packages it needs and start Khamsin at boot
  3. Add Khamsin to the update list in Mainsail and Fluidd

An oven still needs a hardware E-stop and an independent over-temperature cutoff.

WELCOME
yes_to "Continue?" || exit 0

replace=
if systemctl list-unit-files --no-legend 2>/dev/null | awk 'tolower($1) == "klipperscreen.service" && $2 == "enabled" {found = 1} END {exit !found}'; then
    echo
    echo "KlipperScreen starts at boot, and both cannot use the display."
    yes_to "Turn off KlipperScreen?" || { echo "Nothing was changed."; exit 0; }
    replace=--replace-klipperscreen
fi

step "Connecting to the oven"
python3 deploy/configure.py --data "$data" --url "$url"

step "Installing the touchscreen"
if systemctl is-active --quiet display-manager.service; then
    # Unquoted on purpose: one argument per package.
    sudo apt-get install -y $(python3 -c 'import json; print(*json.load(open("deploy/system-dependencies.json"))["debian"])')
    sh deploy/install-autostart.sh
else
    # Unquoted on purpose: nothing when empty.
    sh deploy/install-service.sh $replace
fi

step "Adding Khamsin to the update list"
if sh deploy/install-updates.sh --data "$data"; then
    updates="Updates appear in Mainsail and Fluidd."
else
    updates="Updates were not set up. Once the problem above is fixed, run ./install.sh again."
fi

printf '\nKhamsin is installed. %s\n' "$updates"
