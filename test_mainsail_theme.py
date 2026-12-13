import json
import threading
import unittest
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

import mainsail_theme
from moonraker import MoonrakerClient, Unavailable

PREFIX = "/server/files/config/.theme/"


class FakeFiles(BaseHTTPRequestHandler):
    """Moonraker's file API for the .theme folder, kept in server.files."""

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path == "/server/files/directory":
            if not self.server.files:
                self.send_error(400)
                return
            self.reply({"result": {"dirs": [], "files": [{"filename": name} for name in self.server.files]}})
        elif path.path.startswith(PREFIX) and unquote(path.path[len(PREFIX):]) in self.server.files:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.server.files[unquote(path.path[len(PREFIX):])])
        else:
            self.send_error(404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        message = BytesParser().parsebytes(f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body)
        fields = {part.get_param("name", header="content-disposition"): part for part in message.get_payload()}
        assert fields["root"].get_payload() == "config" and fields["path"].get_payload() == ".theme"
        name = fields["file"].get_filename()
        if name in self.server.refuse:
            self.send_error(500)
            return
        self.server.files[name] = fields["file"].get_payload(decode=True)
        self.reply({"action": "create_file"})

    def do_DELETE(self):
        path = urlsplit(self.path)
        if path.path == "/server/files/directory":
            self.server.folder_deletes.append(parse_qs(path.query)["force"][0])
            self.send_error(400) if self.server.files else self.reply({"result": {}})
        elif self.server.files.pop(unquote(path.path[len(PREFIX):]), None) is None:
            self.send_error(404)
        else:
            self.reply({"result": {}})

    def reply(self, document):
        payload = json.dumps(document).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class MainsailThemeTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeFiles)
        self.server.files, self.server.refuse, self.server.folder_deletes = {}, set(), []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.theme = mainsail_theme.MainsailTheme(MoonrakerClient(SimpleNamespace(url=url)))
        self.bundled = mainsail_theme.bundled()

    def test_adds_its_files_and_removes_only_those(self):
        self.assertEqual(self.theme.state(), mainsail_theme.OFF)
        self.assertEqual(self.theme.turn_on(), [])
        self.assertEqual(self.theme.state(), mainsail_theme.ON)
        for name, data in self.bundled.items():
            self.assertEqual(self.server.files[name], data)
        self.assertEqual(self.theme.turn_off(), [])
        self.assertEqual(self.server.files, {})
        self.assertEqual(self.server.folder_deletes, ["false"])
        self.assertEqual(self.theme.state(), mainsail_theme.OFF)

    def test_never_replaces_a_theme_it_did_not_add(self):
        self.server.files["custom.css"] = b"body { color: pink; }"
        self.assertEqual(self.theme.state(), mainsail_theme.OTHER)
        with self.assertRaises(Unavailable):
            self.theme.turn_on()
        self.assertEqual(self.server.files, {"custom.css": b"body { color: pink; }"})

    def test_keeps_files_edited_in_mainsail(self):
        self.theme.turn_on()
        self.server.files["custom.css"] = b"/* my changes */"
        self.assertEqual(self.theme.turn_on(), ["custom.css"])
        self.assertEqual(self.server.files["custom.css"], b"/* my changes */")
        self.assertEqual(self.theme.turn_off(), ["custom.css"])
        self.assertEqual(self.server.files, {"custom.css": b"/* my changes */"})

    def test_update_replaces_old_files_and_drops_retired_ones(self):
        old = {**self.bundled, "custom.css": b"/* old */", "retired.png": b"png"}
        with patch.object(mainsail_theme, "bundled", return_value=old):
            self.theme.turn_on()
        self.assertEqual(self.theme.update(), [])
        self.assertEqual(self.server.files["custom.css"], self.bundled["custom.css"])
        self.assertNotIn("retired.png", self.server.files)
        self.theme.turn_off()
        self.assertEqual(self.server.files, {})

    def test_update_does_nothing_while_off(self):
        self.assertEqual(self.theme.update(), [])
        self.assertEqual(self.server.files, {})

    def test_a_failed_upload_can_still_be_turned_off(self):
        self.server.refuse.add("sidebar-logo.svg")
        with self.assertRaises(OSError):
            self.theme.turn_on()
        self.assertEqual(self.theme.state(), mainsail_theme.ON)
        self.theme.turn_off()
        self.assertEqual(self.server.files, {})


if __name__ == "__main__":
    unittest.main()
