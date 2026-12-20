#!/bin/sh
# Start the touchscreen at boot on a Pi without a desktop, and allow it to change Wi-Fi and brightness.
# Run it as your normal user. It asks for sudo where it needs it.
set -eu

usage() {
    cat <<'USAGE'
Usage: sh deploy/install-service.sh [--simulator | --read-only] [--replace-klipperscreen] [--remove]

  --simulator               Start the simulator instead of connecting to the oven.
  --read-only               Connect to the oven with Start, Stop and manual heat turned off.
  --replace-klipperscreen   Turn off KlipperScreen's service. Both cannot use the display.
  --remove                  Remove the service and the permissions this script added.
USAGE
}

mode=control
replace=no
remove=no
for option in "$@"; do
    case "$option" in
        --simulator) mode=simulator ;;
        --read-only) mode=read-only ;;
        --replace-klipperscreen) replace=yes ;;
        --remove) remove=yes ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

name=khamsin
unit=/etc/systemd/system/$name.service
polkit=/etc/polkit-1/rules.d/50-$name.rules
udev=/etc/udev/rules.d/90-$name-backlight.rules
app=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
user=$(id -un)

if [ "$user" = root ]; then
    echo "Run this as your normal user, without sudo." >&2
    exit 1
fi

if [ "$remove" = yes ]; then
    sudo systemctl disable --now $name.service 2>/dev/null || true
    sudo rm -f "$unit" "$polkit" "$udev"
    if [ -f /etc/X11/Xwrapper.config.before-$name ]; then
        sudo mv /etc/X11/Xwrapper.config.before-$name /etc/X11/Xwrapper.config
    fi
    sudo systemctl daemon-reload
    echo "Removed. KlipperScreen was not turned back on."
    exit 0
fi

case "$app" in
    *[!A-Za-z0-9/._-]*) echo "Move this folder to a path without spaces or symbols: $app" >&2; exit 1 ;;
esac

arguments="--hide-cursor"
if [ "$mode" != simulator ]; then
    if [ ! -f "$app/moonraker.local.json" ]; then
        echo "Khamsin is not set up yet. Run ./install.sh first, or use --simulator." >&2
        exit 1
    fi
    arguments="--moonraker $app/moonraker.local.json $arguments"
    [ "$mode" = read-only ] || arguments="$arguments --enable-controls"
fi

for other in $(systemctl list-unit-files --no-legend 2>/dev/null | awk 'tolower($1) == "klipperscreen.service" && $2 == "enabled" {print $1}'); do
    if [ "$replace" = yes ]; then
        sudo systemctl disable --now "$other"
    else
        echo "$other also starts at boot. Run this again with --replace-klipperscreen to turn it off." >&2
        exit 1
    fi
done

packages=$(python3 -c 'import json, sys; print(*json.load(open(sys.argv[1]))["debian"])' "$app/deploy/system-dependencies.json")
# Unquoted on purpose: one argument per package.
sudo apt-get install -y $packages

# Let X start from a service instead of a login on the screen.
if [ -f /etc/X11/Xwrapper.config ] && [ ! -f /etc/X11/Xwrapper.config.before-$name ]; then
    sudo cp /etc/X11/Xwrapper.config /etc/X11/Xwrapper.config.before-$name
fi
printf 'allowed_users=anybody\nneeds_root_rights=yes\n' | sudo tee /etc/X11/Xwrapper.config >/dev/null

for group in video render input tty; do
    if getent group $group >/dev/null; then sudo usermod -aG $group "$user"; fi
done

# Only this user, and only the NetworkManager actions the Wi-Fi screen needs.
sudo mkdir -p /etc/polkit-1/rules.d
sudo tee "$polkit" >/dev/null <<RULE
polkit.addRule(function(action, subject) {
    var allowed = ["org.freedesktop.NetworkManager.network-control",
                   "org.freedesktop.NetworkManager.wifi.scan",
                   "org.freedesktop.NetworkManager.settings.modify.system",
                   "org.freedesktop.NetworkManager.settings.modify.own"];
    if (subject.user == "$user" && allowed.indexOf(action.id) >= 0) {
        return polkit.Result.YES;
    }
});
RULE

sudo tee "$udev" >/dev/null <<'RULE'
SUBSYSTEM=="backlight", ACTION=="add|change", RUN+="/bin/chgrp video /sys/class/backlight/%k/brightness", RUN+="/bin/chmod g+w /sys/class/backlight/%k/brightness"
RULE
sudo udevadm control --reload
sudo udevadm trigger --subsystem-match=backlight --action=add

# Based on KlipperScreen's service file: https://github.com/KlipperScreen/KlipperScreen (AGPL-3.0)
sudo tee "$unit" >/dev/null <<UNIT
[Unit]
Description=Khamsin filament oven touchscreen
After=systemd-user-sessions.service plymouth-quit-wait.service dbus.socket systemd-logind.service moonraker.service
Wants=dbus.socket systemd-logind.service
ConditionPathExists=/dev/tty0
StartLimitIntervalSec=0

[Service]
Type=simple
User=$user
WorkingDirectory=$app
ExecStart=/usr/bin/xinit /usr/bin/python3 $app/oven_ui.py $arguments -- :0 vt7 -nolisten tcp
ExecStartPost=+/usr/bin/chvt 7
Restart=always
RestartSec=3
PAMName=login
TTYPath=/dev/tty7
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
UtmpIdentifier=tty7
UtmpMode=user

[Install]
WantedBy=multi-user.target
UNIT
sync  # Pulling the plug too soon after this could otherwise leave empty files.
sudo systemctl daemon-reload
sudo systemctl enable $name.service
sudo systemctl restart $name.service

echo "Installed. The touchscreen now starts at boot."
echo "Status: systemctl status $name"
echo "Log:    journalctl -u $name -e"
