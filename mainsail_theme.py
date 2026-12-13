#!/usr/bin/env python3
"""Turn Khamsin's look in Mainsail on or off.

Mainsail reads a custom theme from the .theme folder in Klipper's config folder, and that theme takes
the place of the one chosen in Mainsail's settings. Turning Khamsin's theme off removes only the files
it added, so Mainsail's own theme menu works again. It never replaces a custom theme it did not add.

    python3 mainsail_theme.py on | off | status [--url http://127.0.0.1:7125]
"""

import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request

from moonraker import REQUEST_ERRORS, MoonrakerClient, Unavailable, mapping

FILES = Path(__file__).resolve().parent / "mainsail-theme"
FOLDER = ".theme"
RECORD = "khamsin.json"  # Lists what Khamsin uploaded and its checksums, so only those files are removed.
ON, OFF, OTHER = "on", "off", "other"


def bundled():
    return {path.name: path.read_bytes() for path in sorted(FILES.iterdir()) if path.is_file()}


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def file_path(name):
    return f"/server/files/config/{FOLDER}/{quote(name)}"


class MainsailTheme:
    def __init__(self, client):
        self.client = client

    def send(self, path, data=None, *, method="GET", content_type=None):
        headers = {"Accept": "application/json"}
        if self.client.api_key:
            headers["X-Api-Key"] = self.client.api_key
        if content_type:
            headers["Content-Type"] = content_type
        request = Request(self.client.settings.url + path, data=data, headers=headers, method=method)
        with self.client.opener.open(request, timeout=10) as response:
            return response.read()

    def present(self):
        """Names of the files in Mainsail's theme folder."""
        try:
            body = self.send("/server/files/directory?" + urlencode({"path": f"config/{FOLDER}"}))
        except HTTPError as error:
            if error.code in {400, 404}:  # Moonraker answers 400 when the folder does not exist.
                return set()
            raise
        files = mapping(mapping(json.loads(body)).get("result")).get("files")
        names = (mapping(item).get("filename") for item in files) if isinstance(files, list) else ()
        return {name for name in names if isinstance(name, str)}

    def read(self, name):
        try:
            return self.send(file_path(name))
        except HTTPError as error:
            if error.code == 404:
                return None
            raise

    def record(self):
        try:
            saved = json.loads(self.read(RECORD) or b"{}")
        except ValueError:
            return {}
        return {name: value for name, value in mapping(saved).items() if isinstance(value, str)}

    def upload(self, name, data):
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode()
                 for field, value in (("root", "config"), ("path", FOLDER))]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                     "Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        self.send("/server/files/upload", b"".join(parts), method="POST",
                  content_type=f"multipart/form-data; boundary={boundary}")

    def delete(self, name):
        try:
            self.send(file_path(name), method="DELETE")
        except HTTPError as error:
            if error.code != 404:
                raise

    def state(self):
        names = self.present()
        if RECORD in names:
            return ON
        return OTHER if names else OFF

    def turn_on(self):
        """Add or update Khamsin's files. Return the names of any left alone because they were edited."""
        names = self.present()
        record = self.record() if RECORD in names else {}
        foreign = names - set(record) - {RECORD}
        if foreign:
            raise Unavailable("Theme", "Mainsail already has a custom theme. Remove the files in its "
                                       ".theme folder first, from Mainsail's Machine page.")
        files = bundled()
        edited = self.edited(record, names & set(record))
        # Record everything first, so that turning it off can still clean up after a failed upload.
        self.upload(RECORD, json.dumps({**record, **{name: checksum(data) for name, data in files.items()}},
                                       indent=2).encode())
        for name, data in files.items():
            if name not in edited:
                self.upload(name, data)
        for name in set(record) - set(files) - edited:  # Files that an older version added.
            self.delete(name)
        final = {name: record[name] if name in edited else checksum(data) for name, data in files.items()}
        final.update({name: record[name] for name in edited if name not in files})
        self.upload(RECORD, json.dumps(final, indent=2).encode())
        return sorted(edited)

    def update(self):
        """Bring the files up to date after an update to Khamsin, if the theme is on."""
        return self.turn_on() if self.state() == ON else []

    def turn_off(self):
        """Remove Khamsin's files. Return the names of any left behind because they were edited."""
        record = self.record()
        edited = self.edited(record, self.present() & set(record))
        for name in set(record) - edited:
            self.delete(name)
        self.delete(RECORD)
        try:
            self.send("/server/files/directory?" + urlencode({"path": f"config/{FOLDER}", "force": "false"}),
                      method="DELETE")
        except HTTPError:
            pass  # Not empty: someone else's files stay.
        return sorted(edited)

    def edited(self, record, names):
        """Files Khamsin added that have been changed since."""
        changed = set()
        for name in names:
            data = self.read(name)
            if data is not None and checksum(data) != record[name]:
                changed.add(name)
        return changed


def kept_note(edited):
    return f"Left {', '.join(edited)} alone because it was edited in Mainsail." if edited else ""


def main():
    parser = argparse.ArgumentParser(description="Turn Khamsin's Mainsail theme on or off.")
    parser.add_argument("action", choices=["on", "off", "status"])
    parser.add_argument("--url", default="http://127.0.0.1:7125", help="Moonraker's address.")
    options = parser.parse_args()
    theme = MainsailTheme(MoonrakerClient(SimpleNamespace(url=options.url.rstrip("/"))))
    try:
        if options.action == "status":
            print({ON: "On", OFF: "Off", OTHER: "Off. Mainsail has another custom theme."}[theme.state()])
            return 0
        edited = theme.turn_on() if options.action == "on" else theme.turn_off()
    except Unavailable as error:
        print(error, file=sys.stderr)
        return 1
    except REQUEST_ERRORS as error:
        print(f"Moonraker did not respond: {error}", file=sys.stderr)
        return 1
    print(f"Khamsin's Mainsail theme is {options.action}. Reload Mainsail to see it.")
    if edited:
        print(kept_note(edited))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
