"""Tests for power-loss resilient atomic JSON storage and backup recovery."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.storage.atomic_store import AtomicConfigStore, sanitize_hex_color


class TestAtomicConfigStore(unittest.TestCase):
    def test_recovers_from_corrupted_primary_using_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_dir = Path(tmp)
            store = AtomicConfigStore(settings_dir)
            store.update_top_level({"download_effect": {"style": "pulse", "color_hex": "AA11BB"}})
            store.update_device_config("ram_abc", {"steamos_linked": True, "mode": "thermal"})

            # Simulate abrupt power loss truncating primary settings.json
            (settings_dir / "settings.json").write_text("{truncated", encoding="utf-8")

            recovered = AtomicConfigStore(settings_dir)
            self.assertEqual(recovered.data["download_effect"]["style"], "pulse")
            self.assertEqual(recovered.data["download_effect"]["color_hex"], "AA11BB")

    def test_hex_sanitization(self) -> None:
        self.assertEqual(sanitize_hex_color("#59bde9"), "59BDE9")
        self.assertEqual(sanitize_hex_color("not-hex", "FFFFFF"), "FFFFFF")
        self.assertEqual(sanitize_hex_color("12345", "59BDE9"), "59BDE9")


if __name__ == "__main__":
    unittest.main()
