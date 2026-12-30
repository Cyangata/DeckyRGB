"""Tests for BETA-supported console platforms (Steam Machine, ROG Ally, Xbox ROG Ally, Legion Go S) & sysfs RGB."""

from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.engine.platform_detector import PlatformDetector
from deckyrgb.engine.sysfs_leds import SysfsLedBackend


class TestPlatformAndSysfsBackend(unittest.TestCase):
    def _write_dmi(self, root: Path, vendor: str, product: str, board: str = "") -> None:
        (root / "sys_vendor").write_text(vendor + "\n", encoding="utf-8")
        (root / "product_name").write_text(product + "\n", encoding="utf-8")
        (root / "board_name").write_text(board + "\n", encoding="utf-8")

    def test_detects_all_target_platforms_and_generic_pc(self) -> None:
        cases = [
            ("Valve", "Steam Machine", "", "steam_machine", "Valve Steam Machine (BETA)", True),
            ("ASUSTeK COMPUTER INC.", "ROG Ally RC71L", "", "rog_ally", "ASUS ROG Ally (BETA)", True),
            ("ASUSTeK COMPUTER INC.", "ROG Ally X RC72LA", "", "rog_ally", "ASUS ROG Ally X (BETA)", True),
            ("ASUSTeK COMPUTER INC.", "ROG Xbox Ally", "", "xbox_rog_ally", "ASUS ROG Xbox Ally (BETA)", True),
            ("ASUSTeK COMPUTER INC.", "ROG Xbox Ally X", "", "xbox_rog_ally", "ASUS ROG Xbox Ally X (BETA)", True),
            ("LENOVO", "83L3 Legion Go S", "", "legion_go_s", "Lenovo Legion Go S (BETA)", True),
            # Unsupported handhelds & desktop motherboards cleanly fall back to generic
            ("LENOVO", "83E1 Legion Go", "", "generic", "83E1 Legion Go", False),
            ("Micro-Star International Co., Ltd.", "Claw 8 AI+ A2VM", "", "generic", "Claw 8 AI+ A2VM", False),
            ("Gigabyte Technology Co., Ltd.", "Z790 AORUS", "", "generic", "Z790 AORUS", False),
        ]
        for vendor, product, board, expected_cat, expected_name, expected_beta in cases:
            with tempfile.TemporaryDirectory() as tmp:
                dmi = Path(tmp) / "dmi"
                leds = Path(tmp) / "leds"
                dmi.mkdir()
                leds.mkdir()
                self._write_dmi(dmi, vendor, product, board)
                prof = PlatformDetector(dmi_root=dmi, leds_root=leds).detect(check_services=False)
                self.assertEqual(prof.category, expected_cat, f"Failed for {vendor} {product}")
                self.assertEqual(prof.display_name, expected_name)
                self.assertEqual(prof.is_beta_support, expected_beta)

    def test_steam_machine_17_led_valve_strip_groups_claims_trigger_and_writes_per_led(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            leds_root = Path(tmp)
            for i in range(17):
                d = leds_root / f"valve:rgb:led{i}"
                d.mkdir()
                (d / "multi_index").write_text("red green blue\n", encoding="utf-8")
                (d / "multi_intensity").write_text("0 0 0\n", encoding="utf-8")
                (d / "max_brightness").write_text("255\n", encoding="utf-8")
                (d / "brightness").write_text("0\n", encoding="utf-8")
                (d / "trigger").write_text("[valve-native] none\n", encoding="utf-8")

            backend = SysfsLedBackend(logging.getLogger("test"), leds_root=leds_root)
            devices = backend.discover("steam_machine")
            self.assertEqual(len(devices), 1)
            strip = devices[0]
            self.assertEqual(strip.led_count, 17)
            self.assertFalse(strip.is_single_led)
            self.assertEqual(strip.kind, "valve_strip")

            # Claim exclusive control clears competing kernel trigger
            self.assertTrue(backend.claim_exclusive_control(strip))
            self.assertEqual((leds_root / "valve:rgb:led0" / "trigger").read_text(encoding="utf-8"), "none")

            # Write per-LED frame (first 8 sky-blue #59BDE9, rest off)
            frame = [(89, 189, 233)] * 8 + [(0, 0, 0)] * 9
            self.assertTrue(backend.update_leds(strip, frame))
            self.assertEqual((leds_root / "valve:rgb:led0" / "multi_intensity").read_text(encoding="utf-8"), "89 189 233")
            self.assertEqual((leds_root / "valve:rgb:led0" / "brightness").read_text(encoding="utf-8"), "255")
            self.assertEqual((leds_root / "valve:rgb:led16" / "multi_intensity").read_text(encoding="utf-8"), "0 0 0")
            self.assertEqual((leds_root / "valve:rgb:led16" / "brightness").read_text(encoding="utf-8"), "0")

    def test_handheld_multicolor_respects_channel_order_and_ignores_capslock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            leds_root = Path(tmp)
            # Legion Go S joystick rings with BGR channel order
            ring = leds_root / "legion:rgb:joystick_rings"
            ring.mkdir()
            (ring / "multi_index").write_text("blue green red\n", encoding="utf-8")
            (ring / "multi_intensity").write_text("0 0 0\n", encoding="utf-8")
            (ring / "max_brightness").write_text("100\n", encoding="utf-8")
            (ring / "brightness").write_text("0\n", encoding="utf-8")

            # Noise LED that MUST be ignored
            caps = leds_root / "input0::capslock"
            caps.mkdir()
            (caps / "multi_index").write_text("red green blue\n", encoding="utf-8")
            (caps / "multi_intensity").write_text("0 0 0\n", encoding="utf-8")

            backend = SysfsLedBackend(logging.getLogger("test"), leds_root=leds_root)
            devices = backend.discover("legion_go_s")
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0].name, "Legion Go S Thumbstick RGB")
            self.assertTrue(devices[0].is_single_led)

            # Pure Red (255, 0, 0) written to BGR order -> "0 0 255", brightness scaled to max_brightness=100
            self.assertTrue(backend.update_leds(devices[0], [(255, 0, 0)]))
            self.assertEqual((ring / "multi_intensity").read_text(encoding="utf-8"), "0 0 255")
            self.assertEqual((ring / "brightness").read_text(encoding="utf-8"), "100")

    def test_rog_ally_dual_stick_left_and_right_split_independently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            leds_root = Path(tmp)
            for node_name in ("asus:rgb:left_stick0", "asus:rgb:left_stick1", "asus:rgb:right_stick0", "asus:rgb:right_stick1"):
                d = leds_root / node_name
                d.mkdir()
                (d / "multi_index").write_text("red green blue\n", encoding="utf-8")
                (d / "multi_intensity").write_text("0 0 0\n", encoding="utf-8")
                (d / "max_brightness").write_text("255\n", encoding="utf-8")
                (d / "brightness").write_text("0\n", encoding="utf-8")

            backend = SysfsLedBackend(logging.getLogger("test"), leds_root=leds_root)
            devices = backend.discover("rog_ally")
            by_type = {dev.device_type: dev for dev in devices}
            self.assertIn("stick_left", by_type)
            self.assertIn("stick_right", by_type)
            self.assertEqual(by_type["stick_left"].name, "ROG Ally — Left Stick")
            self.assertEqual(by_type["stick_right"].name, "ROG Ally — Right Stick")
            self.assertEqual(by_type["stick_left"].led_count, 2)
            self.assertEqual(by_type["stick_right"].led_count, 2)

            # Set Left Stick cyan and Right Stick magenta independently
            self.assertTrue(backend.update_leds(by_type["stick_left"], [(0, 255, 255), (0, 255, 255)]))
            self.assertTrue(backend.update_leds(by_type["stick_right"], [(255, 0, 255), (255, 0, 255)]))
            self.assertEqual((leds_root / "asus:rgb:left_stick0" / "multi_intensity").read_text(encoding="utf-8"), "0 255 255")
            self.assertEqual((leds_root / "asus:rgb:right_stick0" / "multi_intensity").read_text(encoding="utf-8"), "255 0 255")


if __name__ == "__main__":
    unittest.main()
