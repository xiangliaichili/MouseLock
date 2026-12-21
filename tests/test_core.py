from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import AppConfig, ConfigError  # noqa: E402
from hotkey import HotkeyError, format_hotkey, parse_hotkey  # noqa: E402


class HotkeyTests(unittest.TestCase):
    def test_default(self):
        hk = parse_hotkey("ctrl+alt+l")
        self.assertEqual(hk.canonical, "ctrl+alt+l")
        self.assertEqual(hk.vk, 0x4C)
        self.assertEqual(hk.label, "Ctrl + Alt + L")

    def test_order_and_spaces(self):
        hk = parse_hotkey(" Alt + CTRL + F10 ")
        self.assertEqual(hk.canonical, "ctrl+alt+f10")
        self.assertEqual(hk.label, "Ctrl + Alt + F10")

    def test_invalid(self):
        for value in (
            "",
            "l",
            "ctrl",
            "ctrl+alt",
            "ctrl+alt+win",
            "alt+f4",
            "win+l",
            "ctrl+alt+delete",
            "shift+l",
        ):
            with self.subTest(value=value):
                with self.assertRaises(HotkeyError):
                    parse_hotkey(value)

    def test_label(self):
        self.assertEqual(format_hotkey("ctrl+shift+pageup"), "Ctrl + Shift + PageUp")


class PasswordTests(unittest.TestCase):
    def test_password_roundtrip(self):
        cfg = AppConfig()
        cfg.set_password("hello-world")
        self.assertTrue(cfg.has_password)
        self.assertTrue(cfg.verify_password("hello-world"))
        self.assertFalse(cfg.verify_password("hello-worlD"))
        self.assertNotIn("hello-world", cfg.pwd_hash)
        self.assertNotIn("hello-world", cfg.salt)

    def test_salt_random(self):
        first, second = AppConfig(), AppConfig()
        first.set_password("same-pass")
        second.set_password("same-pass")
        self.assertNotEqual(first.salt, second.salt)
        self.assertNotEqual(first.pwd_hash, second.pwd_hash)

    def test_too_short(self):
        with self.assertRaises(ValueError):
            AppConfig().set_password("abc")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_tmp"
        self.tmp.mkdir(exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip(self):
        path = self.tmp / "config.json"
        cfg = AppConfig()
        cfg.set_password("123456")
        cfg.unlock_mode = "face"
        cfg.hotkey = "ctrl+shift+k"
        cfg.face_threshold = 55
        cfg.save(path)
        loaded = AppConfig.load(path)
        self.assertTrue(loaded.verify_password("123456"))
        self.assertEqual(loaded.hotkey, "ctrl+shift+k")
        self.assertEqual(loaded.unlock_mode, "face")
        self.assertEqual(loaded.face_threshold, 55)

    def test_broken(self):
        path = self.tmp / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ConfigError):
            AppConfig.load(path)

    def test_normalise(self):
        path = self.tmp / "odd.json"
        path.write_text(
            json.dumps(
                {
                    "hotkey": "bad++",
                    "unlock_mode": "x",
                    "face_threshold": 999,
                    "face_hits": "oops",
                    "iterations": "nope",
                }
            ),
            encoding="utf-8",
        )
        cfg = AppConfig.load(path)
        self.assertEqual(cfg.hotkey, "ctrl+alt+l")
        self.assertEqual(cfg.unlock_mode, "password")
        self.assertEqual(cfg.face_threshold, 95)
        self.assertEqual(cfg.face_hits, 3)
        self.assertEqual(cfg.iterations, 390_000)

    def test_json_has_no_plaintext(self):
        path = self.tmp / "config.json"
        cfg = AppConfig()
        cfg.set_password("secret-123")
        cfg.save(path)
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn("secret-123", raw)


if __name__ == "__main__":
    unittest.main()
