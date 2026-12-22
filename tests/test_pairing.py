from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from pairing import Pairing


class PairingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pair = Pairing(self.root)

    def test_ephemeral_code_persistent_credentials_and_revocation(self):
        code = self.pair.issue()["code"]
        self.assertRegex(code, r"^[0-9]{8}$")
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(ValueError):
            Pairing(self.root).redeem(code, "unpaired")
        first = self.pair.redeem(code, " 태블릿 ")
        with self.assertRaises(ValueError):
            self.pair.redeem(code, "reuse")
        second = self.pair.redeem(self.pair.issue()["code"], "휴대폰")
        devices = self.pair.list_devices()
        self.assertEqual([d["name"] for d in devices], ["태블릿", "휴대폰"])
        self.assertEqual(set(devices[0]), {"id", "name", "created"})
        self.assertIsInstance(devices[0]["created"], float)
        path, = self.root.iterdir()
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for device in (first, second):
            self.assertNotIn(device["token"], path.read_text("utf-8"))
            self.assertTrue(Pairing(self.root).authorized(device["token"]))
        self.pair.revoke(first["id"])
        reopened = Pairing(self.root)
        self.assertFalse(reopened.authorized(first["token"]))
        self.assertTrue(reopened.authorized(second["token"]))
        self.assertEqual(reopened.list_devices(), devices[1:])
        with self.assertRaises(ValueError):
            reopened.revoke(first["id"])

    def test_reissue_and_attempt_limit(self):
        with patch("pairing.secrets.randbelow", side_effect=[123, 456]):
            old = self.pair.issue()["code"]
            new = self.pair.issue()["code"]
        self.assertEqual(old, "00000123")
        for incorrect in (old, "00000000", "", 456, None):
            with self.assertRaises(ValueError):
                self.pair.redeem(incorrect, "phone")
        with self.assertRaises(ValueError):
            self.pair.redeem(new, "phone")
        valid = self.pair.redeem(self.pair.issue()["code"], "phone")
        self.assertTrue(self.pair.authorized(valid["token"]))

    def test_expiry_after_two_minutes_including_clock_changes(self):
        for wall, monotonic in ((1120, 110), (900, 220)):
            with patch("pairing.time.time", return_value=1000), patch("pairing.time.monotonic", return_value=100):
                issued = self.pair.issue()
            self.assertEqual(issued["expires"], 1120)
            with patch("pairing.time.time", return_value=wall), patch("pairing.time.monotonic", return_value=monotonic):
                with self.assertRaises(ValueError):
                    self.pair.redeem(issued["code"], "phone")
        self.assertEqual(self.pair.list_devices(), [])

    def test_invalid_names_and_tokens(self):
        code = self.pair.issue()["code"]
        for name in (None, "", "   ", "x\nalert", "\0", "x" * 81):
            with self.assertRaises(ValueError):
                self.pair.redeem(code, name)
        issued = self.pair.redeem(code, "phone")
        for candidate in (None, 12, "", code, issued["id"], "A" * 43, issued["token"] + " "):
            self.assertFalse(self.pair.authorized(candidate))

    def test_concurrent_redemption_has_one_winner(self):
        code = self.pair.issue()["code"]
        barrier = threading.Barrier(8)

        def redeem(n):
            barrier.wait(timeout=5)
            try:
                return self.pair.redeem(code, "device-" + str(n))
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            winners = [row for row in pool.map(redeem, range(8)) if row]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(self.pair.list_devices()), 1)
        self.assertTrue(self.pair.authorized(winners[0]["token"]))

    def test_failed_storage_does_not_leave_authorized_device(self):
        code = self.pair.issue()["code"]
        with patch("pairing.os.replace", side_effect=OSError("write failure")):
            with self.assertRaises(OSError):
                self.pair.redeem(code, "phone")
        self.assertEqual(self.pair.list_devices(), [])
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
