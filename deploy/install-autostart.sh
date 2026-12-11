#!/bin/sh
# Start the touchscreen fullscreen, with the pointer hidden, when the Raspberry Pi desktop session starts.
#
#   deploy/install-autostart.sh              Start and Stop enabled, using moonraker.local.json
#   deploy/install-autostart.sh --read-only  monitoring only
#   deploy/install-autostart.sh --remove     stop starting the touchscreen at login
set -eu

repo=$(cd "$(dirname "$0")/.." && pwd)
entry="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/filament-oven-ui.desktop"
controls="--enable-controls"

case "${1:-}" in
    "") ;;
    --read-only) controls="" ;;
    --remove)
        rm -f "$entry"
        echo "Removed $entry"
        exit 0
        ;;
    *)
        echo "Usage: $0 [--read-only | --remove]" >&2
        exit 2
        ;;
esac

case "$repo" in
    *[!A-Za-z0-9/._-]*)
        echo "Move the repository to a path with no spaces or special characters: $repo" >&2
        exit 1
        ;;
esac

if [ ! -f "$repo/moonraker.local.json" ]; then
    echo "Create $repo/moonraker.local.json first. See README.md." >&2
    exit 1
fi

mkdir -p "$(dirname "$entry")"
cat > "$entry" <<EOF
[Desktop Entry]
Type=Application
Name=Filament oven touchscreen
Exec=/usr/bin/python3 $repo/oven_ui.py --moonraker $repo/moonraker.local.json $controls --hide-cursor
Path=$repo
X-GNOME-Autostart-enabled=true
EOF
echo "Installed $entry"
echo "The touchscreen starts at the next desktop login. To start it now, run:"
sed -n 's/^Exec=//p' "$entry"
