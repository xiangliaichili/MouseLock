from __future__ import annotations

import queue
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import hooks  # noqa: E402
from hotkey import parse_hotkey  # noqa: E402


class HookLogicTests(unittest.TestCase):
    def setUp(self):
        self.events: queue.Queue = queue.Queue()
        self.locked = threading.Event()
        self.locked.set()
        self.input = hooks.InputHooks(
            self.events, self.locked, parse_hotkey("ctrl+alt+l")
        )

    def tearDown(self):
        self.locked.clear()

    def test_hotkey_matches_and_is_swallowed(self):
        with mock.patch("hooks.current_modifiers", return_value={"ctrl", "alt"}):
            self.assertTrue(self.input._handle_key_down(0x4C))
        self.assertEqual(self.events.get_nowait(), ("hotkey", ""))

    def test_extra_modifier_does_not_match(self):
        with mock.patch("hooks.current_modifiers", return_value={"ctrl", "alt", "shift"}):
            self.assertFalse(self.input._handle_key_down(0x4C))
        self.assertTrue(self.events.empty())

    def test_switch_keys_are_blocked(self):
        with mock.patch("hooks.current_modifiers", return_value={"alt"}):
            self.assertTrue(self.input._handle_key_down(hooks.VK_TAB))
        with mock.patch("hooks.current_modifiers", return_value={"ctrl"}):
            self.assertTrue(self.input._handle_key_down(hooks.VK_ESCAPE))
        with mock.patch("hooks.current_modifiers", return_value=set()):
            self.assertTrue(self.input._handle_key_down(hooks.VK_LWIN))
        self.assertTrue(self.events.empty())

    def test_typing_is_not_blocked(self):
        with mock.patch("hooks.current_modifiers", return_value=set()):
            self.assertFalse(self.input._handle_key_down(0x41))
        self.assertTrue(self.events.empty())

    def test_unlocked_ignores_everything(self):
        self.locked.clear()
        with mock.patch("hooks.current_modifiers", return_value={"ctrl", "alt"}):
            self.assertFalse(self.input._handle_key_down(0x4C))
        self.assertTrue(self.events.empty())


if __name__ == "__main__":
    unittest.main()
