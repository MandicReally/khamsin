import subprocess
import unittest
from unittest.mock import patch

import network
from network import Network

LIST = """*:ShopNet:62:WPA2
 :ShopNet:90:WPA2
 :Back\\:room:40:WPA1 WPA2
 ::80:WPA2
 :Guest:20:
 :Corp:55:WPA2 802.1X
"""


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.commands = []
        self.replies = {}
        self.enterContext(patch("network.subprocess.run", self.run_command))

    def run_command(self, command, **_options):
        self.commands.append(command[1:])
        for start, (code, output) in self.replies.items():
            if " ".join(command[1:]).startswith(start):
                return subprocess.CompletedProcess(command, code, output if not code else "", output if code else "")
        return subprocess.CompletedProcess(command, 0, "", "")

    def test_lists_each_name_once_with_the_connected_one_first(self):
        found = network.parse_networks(LIST, {"Guest": "u1"})
        self.assertEqual([item.ssid for item in found], ["ShopNet", "Corp", "Back:room", "Guest"])
        self.assertTrue(found[0].active)
        self.assertEqual([item.note for item in found],
                         ["Connected", "Company login, not supported here", "Password needed", "Saved"])
        self.assertFalse(found[1].supported)

    def test_connects_to_new_and_saved_networks(self):
        network.connect(Network("My Shop", 50, "WPA2"), "two words")
        network.connect(Network("Old", 50, "WPA2", saved="u2"))
        self.assertEqual(self.commands[0][2:],
                         ["device", "wifi", "connect", "My Shop", "password", "two words"])
        self.assertEqual(self.commands[1][2:], ["connection", "up", "uuid", "u2"])

    def test_explains_failures(self):
        for output, kind, words in (
                ("Error: Connection activation failed: Secrets were required, but not provided.",
                 network.PasswordNeeded, "password"),
                ("Error: Not authorized to control networking.", network.NetworkError, "install-service.sh"),
                ("Error: No network with SSID 'x' found.", network.NetworkError, "range")):
            self.replies = {"--wait": (4, output)}
            with self.assertRaises(kind) as caught:
                network.connect(Network("x", 50, "WPA2"), "password1")
            self.assertIn(words, str(caught.exception))
            self.assertNotIn("password1", str(caught.exception))

    def test_falls_back_when_a_scan_is_refused(self):
        self.replies = {"-t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list --rescan yes": (1, "Scanning not allowed"),
                        "-t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list --rescan no": (0, LIST),
                        "-t -f UUID,TYPE": (0, "u9:802-11-wireless\nu8:802-3-ethernet\n"),
                        "-e no -g 802-11-wireless.ssid": (0, "Back:room\n")}
        found = {item.ssid: item.saved for item in network.scan(fresh=True)}
        self.assertEqual(found["Back:room"], "u9")

    def test_reads_the_address(self):
        self.replies = {"-g IP4.ADDRESS": (0, "\n127.0.0.1/8\n\n10.1.1.5/24\n")}
        self.assertEqual(network.address(), "10.1.1.5")


if __name__ == "__main__":
    unittest.main()
