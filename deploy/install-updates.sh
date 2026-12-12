#!/bin/sh
# List Khamsin in Moonraker's update manager, so Mainsail and Fluidd can update it.
#
#   sh deploy/install-updates.sh [--data FOLDER]   FOLDER is Moonraker's data folder, normally ~/printer_data
set -eu

name=khamsin
data="$HOME/printer_data"
case "${1:-}" in
    "") ;;
    --data) data=${2:?Give the data folder after --data} ;;
    *) echo "Usage: sh deploy/install-updates.sh [--data FOLDER]" >&2; exit 2 ;;
esac

fail() { echo "$1" >&2; exit 1; }

app=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
config="$data/config/moonraker.conf"
services="$data/moonraker.asvc"
[ -f "$config" ] || fail "No moonraker.conf in $data/config. Use --data to name Moonraker's data folder."
[ -f "$services" ] || fail "No moonraker.asvc in $data. Start Moonraker once, then try again."

# Moonraker can only update a clean copy of main that came from GitHub and has a released version.
origin=$(git -C "$app" remote get-url origin 2>/dev/null || true)
case "$origin" in
    https://github.com/*) ;;
    *) fail "This copy did not come from GitHub over https, so Moonraker cannot update it. Clone it from GitHub first." ;;
esac
[ "$(git -C "$app" symbolic-ref --short HEAD 2>/dev/null)" = main ] || fail "Switch to the main branch first: git switch main"
git -C "$app" describe --tags --match 'v[0-9]*' >/dev/null 2>&1 || fail "This copy has no released version yet."

# On a desktop, Khamsin starts with the session and has no service to restart.
managed=$name
[ -f "/etc/systemd/system/$name.service" ] || managed=

end_with_newline() { [ -z "$(tail -c 1 "$1")" ] || echo >> "$1"; }

if grep -q "^\[update_manager $name\]" "$config"; then
    echo "moonraker.conf already lists $name."
else
    end_with_newline "$config"
    cat >> "$config" <<SECTION

[update_manager $name]
type: git_repo
channel: stable
path: $app
origin: $origin
primary_branch: main
system_dependencies: deploy/system-dependencies.json
SECTION
    if [ -n "$managed" ]; then echo "managed_services: $managed"; else echo "is_system_service: False"; fi >> "$config"
    echo "Added $name to moonraker.conf."
fi

# Moonraker may only restart services named in this file.
if [ -n "$managed" ] && ! grep -qx "$name" "$services"; then
    end_with_newline "$services"
    echo "$name" >> "$services"
fi

sudo systemctl restart moonraker
echo "Done. Khamsin appears in the update list in Mainsail and Fluidd."
