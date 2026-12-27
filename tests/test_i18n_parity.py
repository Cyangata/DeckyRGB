"""Verify 100% translation key parity across all supported DeckyRGB locales."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parents[1] / "src" / "i18n" / "locales"


class TestI18nParity(unittest.TestCase):
    def test_all_locales_match_english_keys(self) -> None:
        en_data = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
        en_keys = set(en_data.keys())
        self.assertGreater(len(en_keys), 40)

        locale_files = sorted(LOCALES_DIR.glob("*.json"))
        self.assertEqual(len(locale_files), 8)

        for loc_file in locale_files:
            data = json.loads(loc_file.read_text(encoding="utf-8"))
            self.assertEqual(
                set(data.keys()),
                en_keys,
                f"Key mismatch in {loc_file.name}",
            )
            for key, val in data.items():
                self.assertIsInstance(val, str, f"Non-string value for {key} in {loc_file.name}")
                self.assertTrue(val.strip(), f"Empty translation for {key} in {loc_file.name}")


if __name__ == "__main__":
    unittest.main()
