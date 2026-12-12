"""Wi-Fi through NetworkManager's nmcli."""

import os
import subprocess
from dataclasses import dataclass

CONNECT_SECONDS = 30


class NetworkError(Exception):
    pass


class PasswordNeeded(NetworkError):
    pass


@dataclass(frozen=True)
class Network:
    ssid: str
    signal: int
    security: str = ""
    active: bool = False
    saved: str = ""  # NetworkManager's connection UUID

    @property
    def supported(self):
        return "802.1X" not in self.security

    @property
    def bars(self):
        return min(4, max(1, (self.signal + 24) // 25))

    @property
    def note(self):
        if self.active:
            return "Connected"
        if not self.supported:
            return "Company login, not supported here"
        if self.saved:
            return "Saved"
        return "Password needed" if self.security else "Open"


def fields(line):
    """Split one line of nmcli's terse output, where a backslash protects a colon."""
    parts, current, protected = [], "", False
    for character in line:
        if protected:
            current, protected = current + character, False
        elif character == "\\":
            protected = True
        elif character == ":":
            parts.append(current)
            current = ""
        else:
            current += character
    return [*parts, current]


def nmcli(*arguments, timeout=15):
    try:
        done = subprocess.run(["nmcli", *arguments], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env={**os.environ, "LC_ALL": "C.UTF-8"})
    except FileNotFoundError as error:
        raise NetworkError("Wi-Fi setup needs NetworkManager.") from error
    except subprocess.TimeoutExpired as error:
        raise NetworkError("Wi-Fi did not respond in time.") from error
    except OSError as error:
        raise NetworkError("Wi-Fi setup is not available.") from error
    if done.returncode:
        raise explain(done.stderr + done.stdout)
    return done.stdout


def explain(output):
    text = output.lower()
    if "not authorized" in text or "insufficient privileges" in text:
        return NetworkError("Changing Wi-Fi is not allowed yet. Run deploy/install-service.sh.")
    if "secrets were required" in text or "802-11-wireless-security" in text or "wifi-sec" in text:
        return PasswordNeeded("That password did not work.")
    if "no network with ssid" in text or "could not be found" in text:
        return NetworkError("That network is out of range.")
    if "wi-fi device" in text or "wifi device" in text:
        return NetworkError("No Wi-Fi adapter found.")
    return NetworkError("Could not connect.")


def parse_networks(text, saved):
    """Return one entry per name, strongest first, with the connected network on top."""
    best: dict[str, Network] = {}
    for line in text.splitlines():
        parts = fields(line)
        if len(parts) != 4 or not parts[1] or not parts[2].isdigit():
            continue
        active, ssid, signal, security = parts
        found = Network(ssid, int(signal), security.strip().removeprefix("--"), active == "*", saved.get(ssid, ""))
        current = best.get(ssid)
        if current is None or (found.active, found.signal) > (current.active, current.signal):
            best[ssid] = found
    return sorted(best.values(), key=lambda network: (not network.active, -network.signal))


def saved_networks():
    saved = {}
    for line in nmcli("-t", "-f", "UUID,TYPE", "connection", "show").splitlines():
        parts = fields(line)
        if len(parts) == 2 and parts[1] == "802-11-wireless":
            ssid = nmcli("-e", "no", "-g", "802-11-wireless.ssid", "connection", "show", parts[0])
            saved[ssid.rstrip("\n")] = parts[0]
    return saved


def scan(fresh=False):
    command = ("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan")
    try:
        text = nmcli(*command, "yes" if fresh else "auto", timeout=25)
    except NetworkError:
        if not fresh:
            raise
        text = nmcli(*command, "no")  # A scan right after another one is refused.
    return parse_networks(text, saved_networks())


def connect(network, password=None):
    wait = ("--wait", str(CONNECT_SECONDS))
    if password is None and network.saved:
        nmcli(*wait, "connection", "up", "uuid", network.saved, timeout=CONNECT_SECONDS + 10)
        return
    command = [*wait, "device", "wifi", "connect", network.ssid]
    if password:
        command += ["password", password]
    nmcli(*command, timeout=CONNECT_SECONDS + 10)


def address():
    """Return the first IPv4 address in use, or an empty string."""
    for line in nmcli("-g", "IP4.ADDRESS", "device", "show").splitlines():
        found = line.split("|")[0].strip().split("/")[0]
        if found and not found.startswith("127."):
            return found
    return ""
