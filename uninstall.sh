#!/bin/sh
# Remove Khamsin from this Raspberry Pi, and undo what install.sh changed.
#
#   ./uninstall.sh [--data FOLDER] [--url URL]
#
#   --data FOLDER   Moonraker's data folder, if it is not ~/printer_data
#   --url URL       Moonraker's address, if it is not http://127.0.0.1:7125
set -eu

yes_to() {  # yes_to QUESTION DEFAULT
    printf '%s (y/n) [%s]: ' "$1" "$2"
    read -r answer || exit 1
    case "${answer:-$2}" in [Yy]*) return 0 ;; *) return 1 ;; esac
}
step() { printf '\n== %s\n' "$1"; }

# A function, so the shell has read all of it before this file is deleted.
main() {
    app=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
    cd "$app"
    data="$HOME/printer_data"
    url=http://127.0.0.1:7125
    while [ $# -gt 0 ]; do
        case "$1" in
            --data) data=${2:?Give a folder after --data}; shift 2 ;;
            --url) url=${2:?Give an address after --url}; shift 2 ;;
            -h|--help) sed -n '2,7s/^# \{0,1\}//p' "$0"; exit 0 ;;
            *) echo "Unknown option: $1. Try ./uninstall.sh --help" >&2; exit 2 ;;
        esac
    done
    if [ "$(id -u)" = 0 ]; then
        echo "Run this as your normal user, without sudo. It asks for your password when needed." >&2
        exit 1
    fi

    cat <<'PLAN'
This removes Khamsin from this Pi:
  - the touchscreen app and its startup service
  - its line in printer.cfg, after saving a backup
  - its entry in the Mainsail and Fluidd update list
  - its Mainsail theme, if turned on

Klipper, Moonraker, Mainsail and the rest of your configuration stay.

PLAN
    yes_to "Remove Khamsin?" y || exit 0
    settings="${XDG_CONFIG_HOME:-$HOME/.config}/khamsin"
    forget=
    echo "Your settings are the colors, rotation, presets and temperature limit."
    if yes_to "Delete those too?" n; then forget=--forget; fi

    # First, because it stops here if the oven is running or Klipper needs these files.
    step "Removing Khamsin from Klipper and Moonraker"
    python3 deploy/unconfigure.py --data "$data" --url "$url" $forget
    python3 app/mainsail_theme.py off --url "$url" >/dev/null \
        || echo "The Mainsail theme was not removed. Delete Khamsin's files from the .theme folder in Mainsail."

    step "Removing the touchscreen"
    sh deploy/install-autostart.sh --remove
    sh deploy/install-service.sh --remove
    if [ -n "$forget" ]; then rm -rf -- "$settings"; fi

    screen=$(systemctl list-unit-files --no-legend 2>/dev/null | awk 'tolower($1) == "klipperscreen.service" && $2 == "disabled" {print $1; exit}')
    if [ -n "$screen" ] && yes_to "KlipperScreen is installed but turned off. Turn it on?" y; then
        sudo systemctl enable --now "$screen"
    fi

    echo
    if [ -f "$app/oven_ui.py" ] && [ "$app" != "$HOME" ] \
        && yes_to "Delete $app, including any recipes listed in moonraker.local.json?" y; then
        cd /
        rm -rf -- "$app"
    else
        echo "Kept $app."
    fi
    sync
    printf '\nKhamsin is removed. The system packages it used were left installed.\n'
    if [ -z "$forget" ]; then echo "Your settings were kept for next time."; fi
    exit 0
}

main "$@"
